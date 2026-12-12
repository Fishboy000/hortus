// 侧栏树「就地展开/收起」动画的一次性 DOM 级回归：真实执行 ui.js + components/sidebar.js，
// 断言「展开播 0→自然高、收起先播完再删状态重画、连点取消重扩、嵌套只动被点的那层、
// reduced-motion / 拖拽中即时、批量与 reveal 清在途、外部重画不被在途收起反向覆盖」。
// 沿用 _ft_drag.js 的最小 DOM stub 路子，不碰浏览器、不碰真实数据。
//
// 用法：node tools/_sb_anim.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');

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
    style: new Proxy({}, {                   // 对齐浏览器：未设置的样式属性读回 ''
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
    getBoundingClientRect() { return { top: 0, left: 0, width: 280, height: 28, bottom: 28, right: 280 }; },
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
  Object.defineProperty(node, 'offsetHeight', { get: () => node.children.length * 28 });
  Object.defineProperty(node, 'scrollHeight', { get: () => node.children.length * 28 });
  Object.defineProperty(node, 'isConnected', {
    get: () => { let n = node; while (n._parent) n = n._parent; return n._root; },
  });
  return node;
}

/* 支持 .a.b、[data-id="x"]、:not(.c) 的组合（被测代码只用到这些） */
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
function collect(root, sel) {
  const out = [];
  (function walk(n) {
    n.children.forEach((c) => { if (matches(c, sel)) out.push(c); walk(c); });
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

function load(src) {
  return new Function('window', 'document', 'setTimeout', 'clearTimeout', src);
}
const args = [win, doc, fakeSetTimeout, fakeClearTimeout];

/* ---------------- Garden 部件 stub ---------------- */
const G = win.Garden;
const C = { id: 4, name: '十月', type: 'folder', children: [] };
const B = { id: 2, name: '2026', type: 'folder', children: [C] };
const D = { id: 3, name: '素材', type: 'folder', children: [] };
const A = { id: 1, name: '开发日志', type: 'folder', children: [B, D] };
const E = { id: 5, name: '草稿箱', type: 'folder', children: [] };
const ALL = [A, B, C, D, E];
const state = {
  loaded: true,
  currentId: null,
  activeTags: [],
  selectedId: null,
  index: new Map(ALL.map((n) => [n.id, n])),
  parentOf: new Map([[1, null], [2, 1], [4, 2], [3, 1], [5, null]]),
};
G.store = {
  get: () => state,
  nodeOf: (id) => state.index.get(id) || null,
  kidsOfFolder: (id) => (id === null || id === undefined ? [A, E] : (state.index.get(id) || {}).children || []),
  attachmentCountOf: () => 0,
};
let dragging = false;
G.treedrag = { attach() {}, isDragging: () => dragging, resync() {} };

load(JS('ui.js'))(...args);
load(JS('components/inlineanim.js'))(...args);
load(JS('components/sidebar.js'))(...args);

/* ---------------- 挂载 ---------------- */
const host = makeEl('div');
host._root = true;
let renders = 0;
const opts = {
  onSelect() {}, onEnter() {}, onHover() {}, onLeave() {},
  onRerender() { renders += 1; G.sidebar.renderTree(host, opts); },
};
G.sidebar.renderTree(host, opts);
renders += 1;

const rowOf = (id) => host.querySelector(`.node[data-id="${id}"]`);
const chevOf = (id) => rowOf(id).querySelector('.chev');
const clickChev = (id) => chevOf(id).dispatch('click', { stopPropagation() {} });
const kidsOf = (id) => {
  const wrap = rowOf(id).parentNode;
  return wrap.querySelector('.inline-children');
};
const endAnim = (kids) => kids.dispatch('transitionend', { propertyName: 'height' });
const rowCount = () => host.querySelectorAll('.node').length;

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

/* ---------------- 场景 ---------------- */
console.log('初始结构');
eq(rowCount(), 2, '顶层只有 A / E 两行');
eq(chevOf(1).textContent, '▸', '未展开箭头朝右');
eq(host.querySelectorAll('.inline-children').length, 0, '没有子层容器');
eq(chevOf(5).style.visibility, 'hidden', '叶子节点箭头隐藏');
eq(chevOf(5)._listeners.click, undefined, '叶子节点箭头不挂点击');
eq(G.sidebar.isExpanded(1), false, '初始未展开');

console.log('展开 A：重画后播 0→自然高');
clickChev(1);
eq(renders, 2, '展开触发一次重画');
eq(G.sidebar.isExpanded(1), true, '展开状态已记');
eq(chevOf(1).textContent, '▾', '箭头朝下');
eq(rowCount(), 4, '子行 B / D 已出现');
let kids = kidsOf(1);
eq(kids.classList.contains('tree-anim'), true, '子层容器进入动画态');
eq(kids.style.height, '56px', '高度飞向自然高（2 行 × 28）');
eq(kids.style.opacity, '1', '淡入目标 1');
endAnim(kids);
eq(kids.classList.contains('tree-anim'), false, '播完摘动画态');
eq(kids.style.height, '', '播完交回自然布局');
eq(kids.style.opacity, '', '播完清透明度');
eq(renders, 2, '展开动画结束不再重画');

console.log('嵌套展开 B：只动被点的那层');
clickChev(2);
eq(renders, 3, '嵌套展开一次重画');
eq(rowCount(), 5, '孙行 C 已出现');
eq(kidsOf(2).classList.contains('tree-anim'), true, 'B 的子层在播动画');
eq(kidsOf(1).classList.contains('tree-anim'), false, 'A 的子层不跟着播');
eq(kidsOf(1).style.height, '', 'A 的子层高度不受影响');
endAnim(kidsOf(2));

console.log('收起 B：先播完再删状态重画');
clickChev(2);
eq(renders, 3, '收起动画期间不重画');
eq(chevOf(2).textContent, '▸', '箭头立刻给收起反馈');
eq(G.sidebar.isExpanded(2), true, '播完前展开状态还在');
kids = kidsOf(2);
eq(kids.classList.contains('tree-anim'), true, '收起进入动画态');
eq(kids.style.height, '0px', '高度收向 0');
eq(kids.style.opacity, '0', '淡出目标 0');
endAnim(kids);
eq(renders, 4, '播完才重画');
eq(G.sidebar.isExpanded(2), false, '播完删展开状态');
eq(kidsOf(2), null, '子层容器已移除');
eq(rowCount(), 4, '孙行收回去');
eq(chevOf(2).textContent, '▸', '重画后箭头仍朝右');

console.log('连点：收起播到一半再点 = 重新展开');
clickChev(1);
eq(renders, 4, 'A 收起在途');
const oldKids = kidsOf(1);
eq(oldKids.style.height, '0px', 'A 正在收');
clickChev(1);
eq(renders, 5, '再点一下重画重扩');
eq(G.sidebar.isExpanded(1), true, '状态回到展开');
eq(oldKids.isConnected, false, '旧容器已 detach');
eq(oldKids.classList.contains('tree-anim'), false, '旧容器动画被取消清理');
eq(oldKids.style.height, '', '旧容器内联样式清掉');
kids = kidsOf(1);
eq(kids.classList.contains('tree-anim'), true, '新容器重新播展开');
eq(kids.style.height, '56px', '新容器飞向自然高');
oldKids.dispatch('transitionend', { propertyName: 'height' });
eq(renders, 5, '旧容器的迟到事件不再起作用');
endAnim(kids);
eq(renders, 5, '新容器播完不重画');

console.log('兜底超时：transitionend 不来也能收摊');
clickChev(1);
eq(G.sidebar.isExpanded(1), true, '收起在途状态仍在');
fireTimers();
eq(renders, 6, '超时兜底触发重画');
eq(G.sidebar.isExpanded(1), false, '超时后状态收掉');
eq(kidsOf(1), null, '子层容器移除');

console.log('reduced-motion：全部即时');
reduced = true;
clickChev(1);
eq(renders, 7, '展开即时重画');
eq(host.querySelectorAll('.tree-anim').length, 0, '没有动画态');
eq(kidsOf(1).style.height, '', '高度直接自然值');
clickChev(1);
eq(renders, 8, '收起即时重画');
eq(G.sidebar.isExpanded(1), false, '收起即时生效');
eq(kidsOf(1), null, '子层直接移除');
reduced = false;

console.log('拖拽中：不播动画免得晃落点');
dragging = true;
clickChev(1);
eq(renders, 9, '展开即时');
eq(host.querySelectorAll('.tree-anim').length, 0, '拖拽中无动画');
clickChev(1);
eq(renders, 10, '收起即时');
eq(kidsOf(1), null, '拖拽中收起直接移除');
dragging = false;

console.log('resetExpanded：清在途收起');
clickChev(1);
endAnim(kidsOf(1));
clickChev(1);
eq(renders, 11, '收起在途');
G.sidebar.resetExpanded();
fireTimers();
eq(renders, 11, '在途动画被取消，没有迟到重画');
eq(G.sidebar.isExpanded(1), false, '状态已清');
opts.onRerender();
eq(kidsOf(1), null, '重画后无子层');

console.log('expandNode：拖拽悬停撞上在途收起 = 救回展开');
clickChev(1);
endAnim(kidsOf(1));
clickChev(1);
eq(G.sidebar.expandNode(1), true, '在途收起被撤掉，算一次展开');
eq(G.sidebar.isExpanded(1), true, '状态保住');
opts.onRerender();
eq(!!kidsOf(1), true, '重画后子层在');
eq(kidsOf(1).classList.contains('tree-anim'), false, 'expandNode 路径不播动画（调用方重画）');
fireTimers();
eq(G.sidebar.isExpanded(1), true, '没有迟到的收起');
eq(G.sidebar.expandNode(1), false, '已展开时返回 false');

console.log('reveal：祖先链在途收起也要清');
G.sidebar.expandAll();
opts.onRerender();
clickChev(1);
clickChev(2);
eq(G.sidebar.isExpanded(1), true, 'A 收起在途');
const chain = G.sidebar.reveal(4);
eq(chain, [1, 2], '祖先链根→父');
fireTimers();
eq(G.sidebar.isExpanded(1), true, 'A 保住');
eq(G.sidebar.isExpanded(2), true, 'B 保住');
opts.onRerender();
eq(rowCount(), 5, '重画后 C 可见');

console.log('expandAll / collapseAll：批量即时且清在途');
G.sidebar.collapseAll();
opts.onRerender();
eq(rowCount(), 2, '收起全部回到顶层');
G.sidebar.expandAll();
opts.onRerender();
eq(rowCount(), 5, '展开全部铺开');
eq(host.querySelectorAll('.tree-anim').length, 0, '批量不播动画');
clickChev(1);
G.sidebar.collapseAll();
fireTimers();
eq(G.sidebar.isExpanded(1), false, '在途收起被批量取消');
opts.onRerender();
eq(rowCount(), 2, '重画后只剩顶层');

console.log('外部重画守卫：在途收起不反向覆盖新状态');
clickChev(1);
endAnim(kidsOf(1));
clickChev(1);
kids = kidsOf(1);
const r0 = renders;
opts.onRerender();                       // 模拟数据同步重画
eq(kids.isConnected, false, '旧容器被重画 detach');
eq(G.sidebar.isExpanded(1), true, '重画仍按展开集合画');
kids.dispatch('transitionend', { propertyName: 'height' });
eq(renders, r0 + 1, '迟到的收起不改状态也不重画');
eq(G.sidebar.isExpanded(1), true, '展开状态保住');
eq(!!kidsOf(1), true, '子层仍在');

console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
process.exit(failed ? 1 : 0);