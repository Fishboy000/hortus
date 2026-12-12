// 功能区拖拽的一次性 DOM 级回归：真实执行 ui.js + features.js + settings-features.js，
// 从 pointerdown 一路走到 pointerup / Esc，断言「↑↓ 已删、试一下/设置原样、拖拽落位算账、
// 原地松手与取消不写配置」。沿用 _td_drag.js 的最小 DOM stub 路子，不碰浏览器、不碰真实数据。
//
// 用法：node tools/_ft_drag.js   （退出码 0 = 全过）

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
    style: { transform: '' },
    dataset: {},
    children: [],
    _attributes: {},
    _listeners: {},
    _parent: null,
    _text: '',
    _rect: { top: 0, left: 0, width: 300, height: 28, bottom: 28, right: 300 },
    appendChild(child) { child._parent = node; node.children.push(child); return child; },
    append(...kids) { kids.forEach((child) => node.appendChild(child)); },
    setAttribute(name, value) { node._attributes[name] = String(value); },
    contains(child) { return child === node || node.children.some((kid) => kid === child || kid.contains(child)); },
    removeChild(child) {
      const i = node.children.indexOf(child);
      if (i >= 0) node.children.splice(i, 1);
      child._parent = null;
      return child;
    },
    addEventListener(type, fn) { (node._listeners[type] ||= []).push(fn); },
    removeEventListener(type, fn) {
      node._listeners[type] = (node._listeners[type] || []).filter((x) => x !== fn);
    },
    dispatch(type, event) { (node._listeners[type] || []).slice().forEach((fn) => fn(event)); },
    querySelectorAll(sel) { return collect(node, sel); },
    querySelector(sel) { return collect(node, sel)[0] || null; },
    closest() { return null; },
    cloneNode(deep) {
      const copy = makeEl(node.tagName);
      copy.className = node.className;
      Object.assign(copy.dataset, node.dataset);
      Object.assign(copy.style, node.style);
      copy._text = node._text;
      if (deep) node.children.forEach((c) => copy.appendChild(c.cloneNode(true)));
      return copy;
    },
    getBoundingClientRect() { return node._rect; },
  };
  Object.defineProperty(node, 'className', {
    get: () => [...classes].join(' '),
    set: (v) => { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
  });
  Object.defineProperty(node, 'textContent', {
    get: () => node._text + node.children.map((c) => c.textContent).join(''),
    set: (v) => { node._text = String(v); node.children.forEach((c) => { c._parent = null; }); node.children = []; },
  });
  Object.defineProperty(node, 'firstChild', { get: () => node.children[0] || null });
  Object.defineProperty(node, 'parentNode', { get: () => node._parent });
  return node;
}

/* 只支持 .a.b 这类纯类选择器（被测代码只用这一种） */
function collect(root, sel) {
  const need = String(sel).split('.').filter(Boolean);
  const out = [];
  (function walk(n) {
    n.children.forEach((c) => {
      if (need.every((k) => c.classList.contains(k))) out.push(c);
      walk(c);
    });
  })(root);
  return out;
}

function flatten(root) {
  const out = [];
  (function walk(n) { n.children.forEach((c) => { out.push(c); walk(c); }); })(root);
  return out;
}

function bus(target) {
  target._listeners = {};
  target.addEventListener = (type, fn) => { (target._listeners[type] ||= []).push(fn); };
  target.removeEventListener = (type, fn) => {
    target._listeners[type] = (target._listeners[type] || []).filter((x) => x !== fn);
  };
  target.dispatch = (type, event) => {
    (target._listeners[type] || []).slice().forEach((fn) => fn(event));
  };
  return target;
}

/* ---------------- 组装 window / document ---------------- */
const doc = bus({ body: makeEl('body'), documentElement: makeEl('html') });
doc.createElement = (tag) => makeEl(tag);
doc.getElementById = () => null;

const win = bus({ Garden: {}, document: doc, console });

/* 计时器可控：落位动画 190ms，测试里手动放行 */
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
  return new Function(
    'window', 'document', 'setTimeout', 'clearTimeout',
    'requestAnimationFrame', 'cancelAnimationFrame', 'getComputedStyle', src,
  );
}
const args = [win, doc, fakeSetTimeout, fakeClearTimeout,
  (fn) => fn(), () => {}, () => ({})];

/* ---------------- Garden 部件 stub ---------------- */
const G = win.Garden;
G.icons = { html: () => '', fill: () => {} };   // 图标模块只出 SVG，测试不关心
const KEY = 'dg-rail-features';
const SEED = ['tree', 'attachments', 'recent', 'fav', 'wander', 'quicknote'];
const store = new Map([
  [KEY, JSON.stringify(SEED)],
  ['dg-rail-trim-v1', '1'],
  ['dg-rail-attach-back-v1', '1'],
]);
G.persist = {
  readJSON: (k, fb) => {
    const raw = store.get(k);
    if (raw === undefined) return fb;
    try { return JSON.parse(raw); } catch (e) { return fb; }
  },
  readStr: (k) => (store.has(k) ? String(store.get(k)) : ''),
  set: (k, v) => { store.set(k, typeof v === 'string' ? v : JSON.stringify(v)); },
};

const panes = [];
let closes = 0;
const opens = [];
const runs = [];
G.settings = {
  register: (p) => panes.push(p),
  close: () => { closes += 1; },
  open: (id) => { opens.push(id); },
};
G.apprail = {
  featureActions: {
    quicknote: () => runs.push('quicknote'),
    wander: () => runs.push('wander'),
    theme: () => runs.push('theme'),
  },
};
G.featureSettings = {
  has: (id) => id === 'wander' || id === 'quicknote',
  open: (id) => opens.push('feature:' + id),
};
const menus = [];
let contextBuilder = null;

load(JS('ui.js'))(...args);
load(JS('components/ctxmenu.js'))(...args);
const bindContextMenu = G.ctxmenu.bind;
load(JS('components/ctxmenu-feature.js'))(...args);
G.ctxmenu.bind = (host, build) => { contextBuilder = build; return bindContextMenu(host, build); };
G.ctxmenu.open = (items, x, y, mark) => menus.push({ items, x, y, mark });
load(JS('features.js'))(...args);
load(JS('components/settings-features.js'))(...args);

/* ---------------- 挂载与布局 ---------------- */
const host = makeEl('div');
let changes = 0;
panes[0].mount(host, { onFeaturesChanged: () => { changes += 1; } });
const listEl = host.querySelectorAll('.feature-list')[0];

const ROW_H = 28;
const onRows = () => listEl.querySelectorAll('.ft-row.on');
function layout() {
  onRows().forEach((r, i) => {
    r._rect = { top: i * ROW_H, left: 10, width: 300, height: ROW_H, bottom: i * ROW_H + ROW_H, right: 310 };
  });
}
layout();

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

/* ---------------- 合成指针事件 ---------------- */
function pe(type, x, y, extra) {
  return Object.assign({
    type,
    button: 0,
    clientX: x,
    clientY: y,
    target: { closest: () => null },
    preventDefault() {},
    stopPropagation() {},
  }, extra || {});
}
const rowOf = (id) => onRows().find((r) => r.dataset.id === id);
const startOn = (id) => {
  const r = rowOf(id);
  r.dispatch('pointerdown', pe('pointerdown', 100, r._rect.top + 14));
  return r;
};
const moveTo = (x, y) => win.dispatch('pointermove', pe('pointermove', x, y));
const up = () => win.dispatch('pointerup', pe('pointerup', 100, 0));
const ghost = () => doc.body.children.find((c) => c.classList.contains('ft-ghost')) || null;
const ids = () => G.features.enabled();

/* ---------------- 场景 ---------------- */
console.log('结构与右键菜单');
eq(ids(), SEED, '初始顺序 = 种子配置');
eq(onRows().length, 6, '已添加 6 行');
eq(flatten(listEl).filter((n) => n.dataset && n.dataset.op).length, 0, '↑↓ 移动按钮已删干净');
const wanderRow = rowOf('wander');
const offTheme = listEl.querySelectorAll('.ft-row').find((r) => r.dataset.id === 'theme');
const dotsOf = (row) => row.children.find((c) => c.classList.contains('ft-dots')) || null;
const wanderDots = dotsOf(wanderRow);
eq(wanderDots.className, 'ft-dots', '行内只保留三点菜单按钮');
eq(wanderDots.title, '更多：功能设置 / 使用 / 移除或添加', '三点按钮 title 写明菜单用途');
eq(wanderDots._attributes['aria-label'], '更多：随机漫游', '三点按钮有无障碍名称');
eq(flatten(listEl).filter((n) => n.tagName === 'BUTTON').every((n) => n.classList.contains('ft-dots')), true,
  '旧的试一下 / 设置 / 移除按钮已全部收进菜单');
wanderDots.dispatch('click', { stopPropagation() {} });
eq(menus.length, 1, '点三点打开同一份右键菜单');
eq(menus[0].items.filter((item) => !item.sep).map((item) => item.id), ['setup', 'use', 'take'],
  '菜单依次为功能设置 / 使用 / 移除');
eq(menus[0].items.filter((item) => !item.sep).every((item) => !item.disabled), true,
  '可配置且有动作的功能三项都可用');
const context = contextBuilder({ target: { closest: () => wanderRow } });
eq(context.mark === wanderRow, true, '右键命中行高亮');
eq(context.items.filter((item) => !item.sep).map((item) => item.id), ['setup', 'use', 'take'],
  '右键与三点共用菜单内容');
const treeItems = contextBuilder({ target: { closest: () => rowOf('tree') } }).items;
eq(treeItems[0].disabled && treeItems[1].disabled, true, '无设置 / 无直接动作的视图菜单项置灰');
eq(contextBuilder({ target: { closest: () => offTheme } }).items[3].label, '添加', '未添加行显示添加');
eq(rowOf('tree').querySelectorAll('.ft-grip').length, 1, '已添加行有拖拽手柄');
eq(rowOf('tree').querySelectorAll('.ft-idx')[0].textContent, '1', '序号从 1 起');

console.log('按钮与阈值');
rowOf('tree').dispatch('pointerdown', pe('pointerdown', 100, 14, { target: { closest: (s) => (s === 'button' ? {} : null) } }));
moveTo(100, 200);
eq(doc.body.classList.contains('ft-dragging'), false, '按在按钮上不起拖');
up();
rowOf('tree').dispatch('pointerdown', pe('pointerdown', 100, 14, { button: 2 }));
moveTo(100, 200);
eq(doc.body.classList.contains('ft-dragging'), false, '右键不起拖');
up();
offTheme.dispatch('pointerdown', pe('pointerdown', 100, 14));
moveTo(100, 200);
eq(doc.body.classList.contains('ft-dragging'), false, '未添加行不可拖');
up();
startOn('tree');
moveTo(102, 16);                          // 位移 2px，没到 4px
eq(doc.body.classList.contains('ft-dragging'), false, '阈值内仍算点击');
up();
fireTimers();
eq(ids(), SEED, '点一下不改顺序');
eq(changes, 0, '点一下不通知轨道');

console.log('往下拖到末尾');
layout();
const treeRow = startOn('tree');
moveTo(100, 200);
eq(doc.body.classList.contains('ft-dragging'), true, '越阈值进入拖拽态');
eq(treeRow.classList.contains('ft-lift'), true, '源行隐身占坑');
eq(listEl.classList.contains('ft-sorting'), true, '列表进入让位动画态');
eq(!!ghost(), true, '幽灵行已抽出');
eq(ghost().style.top, '186px', '幽灵行跟随指针（200 - 抓取偏移 14）');
eq(onRows().slice(1).map((r) => r.style.transform),
   Array(5).fill('translateY(-28px)'), '其余五行上移让位');
up();
eq((win._listeners.pointermove || []).length, 0, '松手即摘监听');
eq(ghost().classList.contains('ft-settle'), true, '幽灵行进入落位动画');
eq(ghost().style.top, '140px', '落位动画飞向第 6 格');
fireTimers();
eq(ids(), ['attachments', 'recent', 'fav', 'wander', 'quicknote', 'tree'], '树拖到末尾');
eq(changes, 1, '落位通知轨道一次');
eq(ghost(), null, '动画结束幽灵行移除');
eq(doc.body.classList.contains('ft-dragging'), false, '拖拽态收摊');
eq(listEl.classList.contains('ft-sorting'), false, '让位动画态收摊');
eq(JSON.parse(store.get(KEY)), ids(), '新顺序写进本设备配置');

console.log('往上拖到开头');
layout();
startOn('quicknote');                     // 现在在第 5 位（下标 4）
moveTo(100, 0);
eq(onRows().slice(0, 4).map((r) => r.style.transform),
   Array(4).fill('translateY(28px)'), '前四行下移让位');
up();
fireTimers();
eq(ids(), ['quicknote', 'attachments', 'recent', 'fav', 'wander', 'tree'], '快捷记录拖到开头');
eq(changes, 2, '再通知一次');

console.log('原地松手');
layout();
const before = ids();
startOn('attachments');                   // 下标 1
moveTo(100, 50);                          // 落点算出来还是下标 1
up();
fireTimers();
eq(ids(), before, '原地松手不改顺序');
eq(changes, 2, '原地松手不通知轨道');
eq(rowOf('attachments').classList.contains('ft-lift'), false, '源行恢复可见');
eq(onRows().every((r) => !r.style.transform), true, '让位平移全部归零');

console.log('Esc 取消');
layout();
startOn('recent');
moveTo(100, 0);
eq(doc.body.classList.contains('ft-dragging'), true, '已进入拖拽');
win.dispatch('keydown', { key: 'Escape' });
eq(ghost().style.top, '56px', '幽灵行飞回原位');
eq(onRows().every((r) => !r.style.transform), true, '取消立刻归零平移');
up();                                     // 取消后再松手应当无事发生
fireTimers();
eq(ids(), before, 'Esc 取消不改顺序');
eq(changes, 2, 'Esc 取消不通知轨道');
eq(ghost(), null, '取消后幽灵行移除');
eq(doc.body.classList.contains('ft-dragging'), false, '取消后拖拽态收摊');

console.log('菜单动作');
layout();
const menuItems = (row) => contextBuilder({ target: { closest: () => row } }).items.filter((item) => !item.sep);
menuItems(rowOf('quicknote'))[1].run();
eq(closes, 1, '使用先收设置面板');
eq(runs, ['quicknote'], '使用执行对应动作');
menuItems(rowOf('quicknote'))[0].run();
eq(opens, ['feature:quicknote'], '功能设置跳对应参数页');
menuItems(rowOf('tree'))[2].run();
eq(ids(), ['quicknote', 'attachments', 'recent', 'fav', 'wander'], '移除生效');
eq(changes, 3, '移除通知轨道');
const offTree = listEl.querySelectorAll('.ft-row').find((r) => r.dataset.id === 'tree' && !r.classList.contains('on'));
menuItems(offTree)[2].run();
eq(ids(), ['quicknote', 'attachments', 'recent', 'fav', 'wander', 'tree'], '添加回来');
eq(changes, 4, '添加通知轨道');
host.querySelectorAll('.ft-reset')[0].dispatch('click', {});
eq(ids(), ['tree', 'attachments', 'recent', 'fav', 'ai'], '恢复默认生效');
eq(changes, 5, '恢复默认通知轨道');

console.log('reorder 边界');
eq(G.features.reorder('graph', 0), false, '不存在的 id 拒绝');
eq(G.features.reorder('tree', 0), false, '已在该位拒绝');
eq(G.features.reorder('tree', 99), true, '越界夹取到末尾');
eq(ids(), ['attachments', 'recent', 'fav', 'ai', 'tree'], '夹取到末尾的结果');
eq(G.features.reorder('tree', 0), true, '拖回开头');
eq(G.features.reorder('ai', 2), true, '移到中间');
eq(ids(), ['tree', 'attachments', 'ai', 'recent', 'fav'], '移到中间的结果');
eq(JSON.parse(store.get(KEY)), ids(), 'reorder 也落本设备配置');

console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
process.exit(failed ? 1 : 0);