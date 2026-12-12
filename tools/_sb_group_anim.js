// 附件组 / 引用组「就地展开收起」的一次性 DOM 级回归：真实执行 ui.js + inlineanim.js +
// components/attachinline.js + components/refinline.js，断言
// 「首帧不播动画、点『显示全部』只动高度不淡入淡出、组头折叠走 0↔自然高、
//   折起态下现拉的行从 0 长上来、过滤态（has-q）两端同高时只落定不播、reduced-motion 即时」。
// 沿用 _sb_anim.js 的最小 DOM stub 路子，不碰浏览器、不碰真实数据。
//
// 用法：node tools/_sb_group_anim.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');
const ROW_H = 28;                                  // 行高：与 _sb_anim 同一口径

/* ---------------- 最小 DOM stub ---------------- */
function makeEl(tag) {
  const classes = new Set();
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    classList: {
      add: (...n) => n.forEach((x) => classes.add(x)),
      remove: (...n) => n.forEach((x) => classes.delete(x)),
      contains: (n) => classes.has(n),
      toggle: (n, on) => { if (on) classes.add(n); else classes.delete(n); },
    },
    style: new Proxy({}, {
      get: (t, k) => (k in t ? t[k] : ''),
      set: (t, k, v) => { t[k] = String(v); return true; },
    }),
    dataset: {},
    children: [],
    _listeners: {},
    _parent: null,
    _text: '',
    _html: '',
    _root: false,
    appendChild(child) { child._parent = node; node.children.push(child); return child; },
    append(...kids) { kids.forEach((k) => node.appendChild(k)); },
    removeChild(child) {
      const i = node.children.indexOf(child);
      if (i >= 0) node.children.splice(i, 1);
      child._parent = null;
      return child;
    },
    remove() { if (node._parent) node._parent.removeChild(node); },
    addEventListener(type, fn) { (node._listeners[type] ||= []).push(fn); },
    removeEventListener(type, fn) {
      node._listeners[type] = (node._listeners[type] || []).filter((x) => x !== fn);
    },
    dispatch(type, event) { (node._listeners[type] || []).slice().forEach((fn) => fn(event)); },
    querySelectorAll(sel) { return collect(node, sel); },
    querySelector(sel) { return collect(node, sel)[0] || null; },
  };
  Object.defineProperty(node, 'className', {
    get: () => [...classes].join(' '),
    set: (v) => { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
  });
  Object.defineProperty(node, 'textContent', {
    get: () => node._text + node.children.map((c) => c.textContent).join(''),
    set: (v) => { node._text = String(v); node.children.forEach((c) => { c._parent = null; }); node.children = []; },
  });
  Object.defineProperty(node, 'innerHTML', {
    get: () => node._html,
    set: (v) => { node._html = String(v); node.children.forEach((c) => { c._parent = null; }); node.children = []; node._text = ''; },
  });
  Object.defineProperty(node, 'firstChild', { get: () => node.children[0] || null });
  Object.defineProperty(node, 'parentNode', { get: () => node._parent });
  Object.defineProperty(node, 'parentElement', { get: () => node._parent });      // 同 parentNode：stub 里没有非元素父级
  Object.defineProperty(node, 'childElementCount', { get: () => node.children.length });
  // 折起态（.folded）只露 5 行；整组收起（父级 .collapsed）时这一块 display:none，量到 0
  Object.defineProperty(node, 'offsetHeight', {
    get: () => {
      if (node._parent && node._parent.classList.contains('collapsed')) return 0;
      const n = node.children.length;
      return (classes.has('folded') && !classes.has('has-q') ? Math.min(n, 5) : n) * ROW_H;
    },
  });
  Object.defineProperty(node, 'scrollHeight', { get: () => node.children.length * ROW_H });
  Object.defineProperty(node, 'isConnected', {
    get: () => { let n = node; while (n._parent) n = n._parent; return n._root; },
  });
  return node;
}

/* 单段选择器：.a.b、[data-id="x"]、:not(.c)（被测代码只用到这些） */
function matches(el, sel) {
  let rest = String(sel);
  const nots = [];
  rest = rest.replace(/:not\(([^)]*)\)/g, (_, s) => { nots.push(s); return ''; });
  const classes = [];
  rest = rest.replace(/\.([\w-]+)/g, (_, c) => { classes.push(c); return ''; });
  const attrs = [];
  rest = rest.replace(/\[([\w-]+)="([^"]*)"\]/g, (_, k, v) => { attrs.push([k, v]); return ''; });
  if (rest.trim()) throw new Error(`stub 不支持的选择器: ${sel}`);
  return classes.every((c) => el.classList.contains(c))
    && attrs.every(([k, v]) => String(el.dataset[k.replace(/^data-/, '')]) === v)
    && nots.every((s) => !matches(el, s));
}

/* 后代组合（`.a .b`）：末段落在 el 上，前面的段沿祖先往回吃完 */
function matchesChain(el, sel) {
  const parts = String(sel).trim().split(/\s+/);
  if (parts.length === 1) return matches(el, parts[0]);
  if (!matches(el, parts[parts.length - 1])) return false;
  let cur = el.parentNode;
  let i = parts.length - 2;
  while (cur && i >= 0) {
    if (matches(cur, parts[i])) i -= 1;
    cur = cur.parentNode;
  }
  return i < 0;
}
function collect(root, sel) {
  const out = [];
  (function walk(n) {
    n.children.forEach((c) => { if (matchesChain(c, sel)) out.push(c); walk(c); });
  })(root);
  return out;
}

function bus(target) {
  target._listeners = {};
  target.addEventListener = (type, fn) => { (target._listeners[type] ||= []).push(fn); };
  target.removeEventListener = (type, fn) => {
    target._listeners[type] = (target._listeners[type] || []).filter((x) => x !== fn);
  };
  target.dispatch = (type, event) => { (target._listeners[type] || []).slice().forEach((fn) => fn(event)); };
  return target;
}

/* ---------------- 组装 window / document ---------------- */
const doc = bus({ body: makeEl('body'), documentElement: makeEl('html') });
doc.createElement = (tag) => makeEl(tag);
doc.getElementById = () => null;
doc.querySelectorAll = (sel) => collect(doc.body, sel);

let reduced = false;
const win = bus({ Garden: {}, document: doc, console, matchMedia: () => ({ matches: reduced }) });

/* 计时器可控：动画兜底超时 260ms，测试里手动放行 */
const timers = [];
let timerSeq = 0;
function fakeSetTimeout(fn, ms) {
  timerSeq += 1;
  timers.push({ id: timerSeq, fn, ms, dead: false });
  return timerSeq;
}
function fakeClearTimeout(id) {
  const t = timers.find((x) => x.id === id);
  if (t) t.dead = true;
}
function fireTimers() {
  timers.filter((t) => !t.dead).forEach((t) => { t.dead = true; t.fn(); });
}

const args = [win, doc, fakeSetTimeout, fakeClearTimeout];
const load = (src) => new Function('window', 'document', 'setTimeout', 'clearTimeout', src);

/* ---------------- Garden 部件 stub ---------------- */
const G = win.Garden;
G.icons = { html: () => '', fill: () => {} };   // 图标模块只出 SVG，测试不关心
const ATT_N = 10;                                  // 这一层 10 个附件：>5 才有「显示全部」
const ATT = Array.from({ length: ATT_N }, (_, i) => ({ id: `att_${i}`, name: `图${i}.png`, exists: true }));
const REF_N = 7;
const refNodes = Array.from({ length: REF_N }, (_, i) => ({
  id: 100 + i, name: `引用${i}`, type: 'note', children: [],
}));
const owner = { id: 1, name: '十月', type: 'folder', children: [], referenced_node_ids: refNodes.map((n) => n.id) };

const state = {
  loaded: true, currentId: 1, activeTags: [], selectedId: null, filterQ: '',
  index: new Map([[1, owner], ...refNodes.map((n) => [n.id, n])]),
  parentOf: new Map([[1, null]]),
};
G.store = {
  get: () => state,
  nodeOf: (id) => state.index.get(id) || null,
  whiteboardOf: () => null,
  kidsOfFolder: () => [],
  attachmentCountOf: (id) => (id === 1 ? ATT_N : 0),
  subscribe() {},
};

const session = {};
G.persist = {
  readSession: (k, def) => (k in session ? session[k] : def),
  writeSession: (k, v) => { session[k] = v; },
};
G.api = { api: { attachmentsList: () => Promise.resolve({ items: ATT }) } };

load(JS('ui.js'))(...args);
load(JS('components/inlineanim.js'))(...args);
load(JS('components/attachinline.js'))(...args);
load(JS('components/refinline.js'))(...args);

/* ---------------- 断言器 ---------------- */
let passed = 0;
let failed = 0;
function eq(actual, expected, label) {
  if (JSON.stringify(actual) === JSON.stringify(expected)) {
    passed += 1;
    console.log(`  ok   ${label}`);
  } else {
    failed += 1;
    console.log(`  FAIL ${label}\n       期望 ${JSON.stringify(expected)}\n       实际 ${JSON.stringify(actual)}`);
  }
}

const host = makeEl('div');
host._root = true;
const noop = {};
const endAnim = (el) => el.dispatch('transitionend', { propertyName: 'height' });
const flush = async () => { for (let i = 0; i < 4; i += 1) await Promise.resolve(); };

(async function main() {
  /* ---------------- 附件组 ---------------- */
  console.log('附件组：首帧只落定，不播动画');
  G.attachinline.render(host, state);
  await flush();
  const group = host.querySelector('.att-group');
  const rows = group.querySelector('.att-rows');
  const showall = group.querySelector('.att-showall');
  const head = group.querySelector('.att-group-head');
  eq(rows.children.length, ATT_N, '10 行都贴上了');
  eq(rows.classList.contains('folded'), true, '默认收起（.folded）');
  eq(rows.classList.contains('tree-anim'), false, '首帧不挂动画态');
  eq(rows.style.height, '', '首帧不写内联高度');

  console.log('附件组：点「显示全部」只动高度，不淡入淡出');
  showall.dispatch('click', { stopPropagation() {} });
  eq(rows.classList.contains('folded'), false, '目标态已落定（第 6 行起进流）');
  eq(rows.classList.contains('tree-anim'), true, '进入动画态');
  eq(rows.style.height, `${ATT_N * ROW_H}px`, '高度飞向全高');
  eq(rows.style.opacity, '', '不淡入淡出（前 5 行本来就在）');
  eq(showall.textContent, '收起', '按钮文案跟上');
  endAnim(rows);
  eq(rows.classList.contains('tree-anim'), false, '播完摘动画态');
  eq(rows.style.height, '', '播完交回自然布局');
  eq(rows.classList.contains('folded'), false, '展开态保持');

  console.log('附件组：「收起」先播完再折起（尾部行滑出去，不是当场消失）');
  showall.dispatch('click', { stopPropagation() {} });
  eq(rows.classList.contains('folded'), false, '动画期尚未折起');
  eq(rows.style.height, `${5 * ROW_H}px`, '高度收向 5 行');
  endAnim(rows);
  eq(rows.classList.contains('folded'), true, '播完才折起');
  eq(rows.style.height, '', '播完清内联高度');

  console.log('附件组：组头折叠走 0 ↔ 自然高');
  head.dispatch('click', {});
  eq(group.classList.contains('collapsed'), false, '动画期 class 还没落定');
  eq(rows.style.height, '0px', '高度收向 0');
  endAnim(rows);
  eq(group.classList.contains('collapsed'), true, '播完才挂 .collapsed');
  eq(rows.style.height, '', '播完清内联高度');
  head.dispatch('click', {});
  eq(rows.style.height, `${5 * ROW_H}px`, '展开：从 0 长回 5 行');
  endAnim(rows);
  eq(group.classList.contains('collapsed'), false, '展开态落定');

  console.log('附件组：过滤态（has-q，两端同高）只落定不播');
  rows.classList.add('folded');
  rows.classList.add('has-q');            // 过滤态下第 6 行起本来就不藏，两端必然同高
  G.inlineanim.cancel(rows);
  const face0 = showall.textContent;
  showall.dispatch('click', { stopPropagation() {} });
  eq(rows.classList.contains('tree-anim'), false, '同高不挂动画态');
  eq(rows.style.height, '', '同高不写内联高度');
  eq(showall.textContent !== face0, true, '文案照样翻面（状态已落定）');
  rows.classList.remove('has-q');

  console.log('附件组：reduced-motion 全部即时');
  reduced = true;
  const face1 = showall.textContent;
  showall.dispatch('click', { stopPropagation() {} });
  eq(rows.classList.contains('tree-anim'), false, '不挂动画态');
  eq(showall.textContent !== face1, true, '目标态直接落定');
  eq(rows.style.height, '', '不写内联高度');
  const wasCollapsed = group.classList.contains('collapsed');
  head.dispatch('click', {});
  eq(group.classList.contains('collapsed'), !wasCollapsed, '组头折叠即时');
  head.dispatch('click', {});
  eq(group.classList.contains('collapsed'), wasCollapsed, '组头展开即时');
  reduced = false;

  console.log('附件组：折叠态下现拉的行从 0 长上来');
  delete session['dg-attach-inline-open'];
  session['dg-attach-inline-collapsed'] = '1';
  const host2 = makeEl('div');
  host2._root = true;
  G.attachinline.render(host2, state);
  const group2 = host2.querySelector('.att-group');
  const rows2 = group2.querySelector('.att-rows');
  eq(group2.classList.contains('collapsed'), true, '按 session 画成折叠');
  eq(rows2.children.length, 0, '折叠态不预取行');
  group2.querySelector('.att-group-head').dispatch('click', {});
  await flush();
  eq(rows2.children.length, ATT_N, '展开后行才到');
  eq(rows2.classList.contains('tree-anim'), true, '到了再播进场');
  eq(rows2.style.height, `${5 * ROW_H}px`, '从 0 长到收起态那 5 行');
  eq(rows2.style.opacity, '1', '整块出现：淡入');
  endAnim(rows2);
  eq(rows2.style.height, '', '播完交回自然布局');
  session['dg-attach-inline-collapsed'] = '0';

  /* ---------------- 引用组 ---------------- */
  console.log('引用组：首帧 / 显示全部 / 组头折叠');
  const host3 = makeEl('div');
  host3._root = true;
  G.refinline.render(host3, state, noop);
  const rgroup = host3.querySelector('.ref-group');
  const rrows = rgroup.querySelector('.ref-rows');
  const rall = rgroup.querySelector('.att-showall');
  eq(rrows.children.length, REF_N, '7 条引用都贴上了');
  eq(rrows.classList.contains('folded'), true, '默认收起');
  eq(rrows.classList.contains('tree-anim'), false, '首帧不挂动画态');
  rall.dispatch('click', { stopPropagation() {} });
  eq(rrows.style.height, `${REF_N * ROW_H}px`, '展开飞向全高');
  eq(rrows.classList.contains('tree-anim'), true, '进入动画态');
  endAnim(rrows);
  eq(rrows.classList.contains('folded'), false, '展开态落定');
  rall.dispatch('click', { stopPropagation() {} });
  eq(rrows.style.height, `${5 * ROW_H}px`, '收起收向 5 行');
  endAnim(rrows);
  eq(rrows.classList.contains('folded'), true, '播完折起');
  rgroup.querySelector('.att-group-head').dispatch('click', {});
  eq(rrows.style.height, '0px', '组头折叠收向 0');
  endAnim(rrows);
  eq(rgroup.classList.contains('collapsed'), true, '播完才挂 .collapsed');

  console.log('兜底超时：transitionend 不来也能收摊');
  rgroup.querySelector('.att-group-head').dispatch('click', {});      // 从收起态展开
  eq(rrows.style.height, `${5 * ROW_H}px`, '展开动画在途（高度写死着）');
  fireTimers();
  eq(rrows.style.height, '', '超时兜底清内联高度');
  eq(rgroup.classList.contains('collapsed'), false, '超时后落在展开态');

  console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
})();
