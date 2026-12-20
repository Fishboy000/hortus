// 拖拽全链路的一次性 DOM 级回归：真实执行 treedrag.js（连真 ui.js），从 pointerdown 一路
// 走到 pointerup，断言「什么时候算拖拽、落点画成什么样、最后调 api 传了什么参数」。
// 落位算账的细节（星标夹取、三区比例）由 tools/_td_dom.js 单独盯，这里只管事件链路。
//
// 不用浏览器：给一套最小 DOM/事件 stub，跑的是真代码。沿用 _rz_dom.js 的路子
// （上次静态 grep 漏过「方法表在 G.api.api 下」这种 bug，所以必须真跑）。
//
// 用法：node tools/_td_drag.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');

/* ---------------- 最小 DOM stub ---------------- */
function klass() {
  const set = new Set();
  return {
    add: (...n) => n.forEach((x) => set.add(x)),
    remove: (...n) => n.forEach((x) => set.delete(x)),
    contains: (n) => set.has(n),
    toggle: (n, on) => { if (on) set.add(n); else set.delete(n); },
    _set: set,
  };
}

function makeEl(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '',
    classList: klass(),
    style: {},
    dataset: {},
    children: [],
    childElementCount: 0,
    isConnected: true,
    offsetParent: {},
    scrollTop: 0,
    _listeners: {},
    _parent: null,
    _rect: { top: 0, bottom: 30, left: 0, right: 200, height: 30 },
    appendChild(child) {
      child._parent = node;
      node.children.push(child);
      node.childElementCount = node.children.length;
      return child;
    },
    append(...kids) { kids.forEach((k) => node.appendChild(k)); },
    remove() {
      if (node._parent) {
        node._parent.children = node._parent.children.filter((x) => x !== node);
        node._parent.childElementCount = node._parent.children.length;
      }
      node.isConnected = false;
    },
    addEventListener(type, fn) { (node._listeners[type] ||= []).push(fn); },
    removeEventListener(type, fn) {
      node._listeners[type] = (node._listeners[type] || []).filter((x) => x !== fn);
    },
    dispatch(type, event) { (node._listeners[type] || []).slice().forEach((fn) => fn(event)); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest() { return null; },
    cloneNode() { return makeEl(tag); },
    getBoundingClientRect() { return node._rect; },
  };
  return node;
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

/* ---------------- 树：四行 + 一个子行，坐标按 30px 排列 ---------------- */
const ROW_H = 30;
function row(id, name, top, hasKids) {
  const node = makeEl('div');
  node.dataset.id = String(id);
  node.dataset.name = name;
  node._rect = { top, bottom: top + ROW_H, left: 0, right: 200, height: ROW_H };
  // armOpen 靠 .count 判断有没有子节点（有子节点才值得悬停展开）
  node.querySelector = (sel) => (sel === '.count' && hasKids ? { textContent: '1' } : null);
  return node;
}

const rows = [
  row(1, '工作', 0, true),  // 0-30
  row(11, '周报', 30),      // 30-60  （工作的子节点，就地展开）
  row(2, '生活', 60),       // 60-90
  row(3, '读书', 90),       // 90-120
];
const treeEl = makeEl('div');
treeEl.id = 'tree';
treeEl._rect = { top: 0, bottom: 300, left: 0, right: 220, height: 300 };
// 组（附件 / 引用）与节点行走两种选择器：没有组时返回空，别把节点行误当成组
treeEl.querySelectorAll = (sel) => (String(sel).includes('group') ? [] : rows);
treeEl.querySelector = (sel) => {
  if (sel === '.att-group') return null;
  const found = /data-id="(\d+)"/.exec(sel);
  return found ? rows.find((r) => r.dataset.id === found[1]) || null : null;
};

/* 面包屑：横在树上方（top -44 / bottom 0），家图标 + 当前层的上一层 */
function crumb(id, name, left, right, home) {
  const node = makeEl('span');
  node.dataset.id = id;
  node.textContent = name;
  if (home) node.classList.add('home');
  node._rect = { top: -44, bottom: 0, left, right, height: 44 };
  return node;
}
const crumbHome = crumb('', '', 0, 20, true);
const crumbWork = crumb('1', '工作', 24, 78);
const crumbsEl = makeEl('div');
crumbsEl.id = 'crumbs';
crumbsEl._rect = { top: -44, bottom: 0, left: 0, right: 220, height: 44 };
crumbsEl.querySelectorAll = (sel) => (sel === '.crumb' ? [crumbHome, crumbWork] : []);

/* ---------------- 假 store：parentOf 决定谁是谁的子孙 ---------------- */
const parentOf = new Map([[1, null], [11, 1], [2, null], [3, null]]);
const nodes = new Map([
  [1, { id: 1, name: '工作', is_starred: false }],
  [11, { id: 11, name: '周报', is_starred: false }],
  [2, { id: 2, name: '生活', is_starred: false }],
  [3, { id: 3, name: '读书', is_starred: false }],
]);
const roots = [nodes.get(1), nodes.get(2), nodes.get(3)];
const state = { parentOf, activeTags: [], filterQ: '' };
const store = {
  get: () => state,
  nodeOf: (id) => nodes.get(Number(id)) || null,
  kidsOfFolder: (id) => {
    if (id === null) return roots;
    return [...parentOf.entries()]
      .filter(([, parent]) => parent === id)
      .map(([child]) => nodes.get(child));
  },
};

/* ---------------- 组装 window / document ---------------- */
const doc = bus({ body: makeEl('body'), documentElement: makeEl('html') });
doc.getElementById = (id) => (id === 'tree' ? treeEl : (id === 'crumbs' ? crumbsEl : null));
doc.querySelectorAll = () => rows;          // endDrag 按 class 清源行标记，这里直接给全部行
doc.createElement = (tag) => makeEl(tag);

let rafSeq = 0;
const rafQueue = [];
const win = bus({
  Garden: {},
  document: doc,
  setTimeout,
  clearTimeout,
  requestAnimationFrame: (fn) => {
    rafSeq += 1;
    rafQueue.push({ id: rafSeq, fn });
    return rafSeq;
  },
  cancelAnimationFrame: (id) => {
    const at = rafQueue.findIndex((x) => x.id === id);
    if (at >= 0) rafQueue.splice(at, 1);
  },
  getComputedStyle: () => ({ paddingLeft: '24px' }),
  console,
});

/* ---------------- 被测代码依赖的那些 Garden 部件 ---------------- */
const calls = [];
let reloaded = 0;
let renders = 0;
const expanded = [];
const G = win.Garden;
G.store = store;
G.api = {
  // 真 api.js 的导出是 { ApiError, api, call, callQuiet, ready }，方法表在 G.api.api 下
  api: {
    move: (id, parentId, index) => {
      calls.push({ id, parentId, index });
      return Promise.resolve({ id });
    },
  },
};
G.ctxmenu = { close() {} };
// 面包屑落点是 v2 加的：treedrop 只认 G.breadcrumbs.targetAt 的返回值
// （{ el, id, name }，home 的 id 为 null）。这里按 breadcrumbs.js 的口径复刻一份，
// 命中面只有上面那两格，坐标照节点的 _rect。
G.breadcrumbs = {
  targetAt(x, y) {
    for (const node of [crumbHome, crumbWork]) {
      const r = node.getBoundingClientRect();
      if (x < r.left || x > r.right || y < r.top || y > r.bottom) continue;
      if (node.classList.contains('home')) return { el: node, id: null, name: '根目录' };
      const id = Number(node.dataset.id);
      if (!id) continue;
      return { el: node, id, name: node.dataset.name || '上一层' };
    }
    return null;
  },
  hover() {},
  close() {},
};
G.hovercard = { hide() {}, shown: 0, show() { G.hovercard.shown += 1; } };
G.sidebar = {
  isExpanded: (id) => expanded.includes(id),
  expandNode: (id) => { expanded.push(id); return true; },
};
G.appside = { renderTree: () => { renders += 1; } };
G.appdata = { reloadTree: () => { reloaded += 1; return Promise.resolve(true); } };
// 落位在 v2 交给了 movecommit（搬完清多选 → 重拉 → 重画 → toast）。这里复刻同样的顺序与
// 计数，断言才还认得出「发了几次、传了什么」；多选那一套由 tools/_ms_menu.js 单独盯。
G.movecommit = {
  run: (ids, parentId, index) => G.api.api.move(ids[0], parentId, index)
    .then((res) => { if (!res) return false; reloaded += 1; renders += 1; return true; }),
};

// 浏览器里 document / setTimeout / requestAnimationFrame 是全局的，这里是 new Function，
// 得显式当参数传进去（否则源码里无前缀的调用会 ReferenceError）。
// 计时器用可控版本：悬停自动展开要等 700ms，真等太慢，测试里手动放行。
const timers = [];
let timerSeq = 0;
function fakeSetTimeout(fn, ms) {
  timerSeq += 1;
  timers.push({ id: timerSeq, fn, ms, dead: false });
  return timerSeq;
}
function fakeClearTimeout(id) {
  const timer = timers.find((t) => t.id === id);
  if (timer) timer.dead = true;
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
  win.requestAnimationFrame, win.cancelAnimationFrame, win.getComputedStyle];

load(JS('ui.js'))(...args);
load(JS('components/treedrop.js'))(...args);
load(JS('components/treedrag.js'))(...args);

// 平时是 sidebar.js::buildRow 负责挂的；这里直接挂，测的就是 treedrag 本身
rows.forEach((each) => G.treedrag.attach(each, store.nodeOf(each.dataset.id)));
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

function startOn(id) {
  const target = rows.find((r) => r.dataset.id === String(id));
  target.dispatch('pointerdown', pe('pointerdown', 100, target._rect.top + 15));
  return target;
}

function moveTo(x, y) {
  win.dispatch('pointermove', pe('pointermove', x, y));
}

function up() {
  win.dispatch('pointerup', pe('pointerup', 0, 0));
}

function reset() {
  calls.length = 0;
  reloaded = 0;
  renders = 0;
  expanded.length = 0;
  timers.length = 0;
  rafQueue.length = 0;
  state.filterQ = '';
  state.activeTags = [];
  doc.body.classList = klass();
  doc.body.children = [];
  rows.forEach((r) => { r.classList = klass(); });
  [crumbHome, crumbWork].forEach((c) => { c.classList = klass(); if (c === crumbHome) c.classList.add('home'); });
  treeEl.scrollTop = 0;
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

/* ---------------- 场景 ---------------- */
async function main() {
  console.log('阈值与点击');
  reset();
  startOn(2);
  moveTo(102, 75);                       // 位移 2px，没到 5px
  eq(doc.body.classList.contains('td-dragging'), false, '位移 2px → 还不算拖拽');
  up();
  await flush();
  eq(calls.length, 0, '只是点了一下 → 不发移动请求');

  console.log('成为子项');
  reset();
  startOn(2);
  moveTo(120, 105);                      // 越阈值：进入拖拽
  eq(doc.body.classList.contains('td-dragging'), true, '位移过 5px → 进入拖拽态');
  eq(rows[0].classList.contains('td-src'), false, '源行是「生活」，不是「工作」');
  moveTo(120, 15);                       // 工作行中部（0-9 是插前，9-21 是子项区）
  moveTo(120, 15);                       // 再发一次：落点需要指针停在目标行上
  eq(rows[0].classList.contains('td-into'), true, '工作行整行高亮 = 成为子项');
  up();
  await flush();
  eq(calls.length, 1, '松手后发一次移动请求');
  eq([calls[0].id, calls[0].parentId], [2, 1], '生活 → 移入工作');
  eq(reloaded, 1, '成功后重拉一次树');

  console.log('行间插位');
  reset();
  startOn(3);                            // 读书（根层第 2 位）
  moveTo(120, 105);
  moveTo(120, 28);                       // 工作行的下缘（行 0-30，after 区是 22-30）
  eq(calls.length, 0, '还没松手，不该有请求');
  up();
  await flush();
  eq(calls.length, 1, '插位发一次请求');
  eq(calls[0].index, 1, '读书插到工作之后 → index 1（摘掉自己后重算的位置）');

  console.log('拖到空白上移一级');
  reset();
  startOn(11);                           // 周报，父级是工作
  moveTo(120, 135);
  moveTo(120, 250);                      // 行下方的空白
  up();
  await flush();
  eq([calls[0].id, calls[0].parentId, calls[0].index], [11, null, undefined],
     '周报上移一级 → 到根目录，追加末尾');

  console.log('拖到面包屑');
  reset();
  startOn(2);                            // 生活
  moveTo(120, 75);                       // 越过阈值：进入拖拽
  moveTo(40, -20);                       // 面包屑「工作」那一格
  eq(crumbWork.classList.contains('td-into'), true, '面包屑格高亮 = 移入那一层');
  up();
  await flush();
  eq(calls.length, 1, '松手后发一次移动请求');
  eq([calls[0].id, calls[0].parentId], [2, 1], '生活 → 移入面包屑「工作」');

  reset();
  startOn(11);                           // 周报，本就在「工作」层
  moveTo(120, 45);
  moveTo(40, -20);                       // 面包屑「工作」= 它已经在的那一层
  eq(doc.body.classList.contains('td-no-drop'), true, '已在目标层 → 禁止光标');
  up();
  await flush();
  eq(calls.length, 0, '原地不动 → 不发请求');

  console.log('非法目标与取消');
  reset();
  startOn(1);                            // 工作
  moveTo(120, 105);
  moveTo(120, 45);                       // 自己（工作）行中部
  eq(doc.body.classList.contains('td-no-drop'), true, '拖到自己身上 → 禁止光标');
  up();
  await flush();
  eq(calls.length, 0, '非法落点松手 → 不发请求');

  reset();
  startOn(2);
  moveTo(120, 105);
  moveTo(120, 15);
  doc.dispatch('keydown', { key: 'Escape', preventDefault() {}, stopPropagation() {} });
  eq(document_dragging(), false, 'Esc → 拖拽态收摊');
  up();
  await flush();
  eq(calls.length, 0, 'Esc 取消后松手 → 不发请求');

  reset();
  startOn(2);
  moveTo(120, 105);
  moveTo(120, 28);                       // 生活插到工作之后 —— 它本来就在那儿
  up();
  await flush();
  eq(calls.length, 0, '原位 → 静默，不发请求也不弹提示');

  console.log('悬停自动展开');
  reset();
  startOn(2);
  moveTo(120, 105);
  moveTo(120, 15);                       // 工作行中部：有子节点、当前折叠
  eq(expanded, [], '刚落上去不展开（要停够时长）');
  fireTimers();
  eq(expanded, [1], '停够时长 → 展开「工作」');
  eq(renders, 1, '展开后重画一次树（重画会走 resync 把拖拽态贴回来）');
  up();
  await flush();

  console.log('边缘自动滚动');
  reset();
  startOn(2);
  moveTo(120, 105);
  moveTo(120, 295);                      // 容器底边 300，进入 24px 热区
  flushRaf();
  eq(treeEl.scrollTop > 0, true, '指针贴底边 → 自动往下滚');

  console.log('重画后 resync');
  reset();
  startOn(2);
  moveTo(120, 105);
  rows[2].classList.remove('td-src');    // 模拟树被重画、DOM 被换掉
  G.treedrag.resync();
  eq(rows[2].classList.contains('td-src'), true, '重画后把源行标记贴回去');
  up();
  await flush();

  console.log('isDragging 与 abort');
  reset();
  startOn(2);
  moveTo(120, 105);
  eq(G.treedrag.isDragging(), true, '拖拽中 isDragging() 为真（app-side 靠它压掉悬停卡）');
  G.treedrag.abort();
  eq(G.treedrag.isDragging(), false, 'abort() 立刻收摊');
  up();
  await flush();
  eq(calls.length, 0, 'abort 之后松手 → 不发请求');

  console.log('松手后的 click 拦截');
  reset();
  startOn(2);
  moveTo(120, 105);
  moveTo(120, 15);
  const beforeClick = (doc._listeners.click || []).length;
  up();
  eq((doc._listeners.click || []).length > beforeClick, true, '松手时装上 click 拦截器');
  await flush();
  eq((doc._listeners.click || []).length, beforeClick, '下一拍就摘掉，不长期挡点击');

  console.log('筛选态与标签态');
  reset();
  state.filterQ = '周报';
  startOn(2);
  moveTo(120, 105);
  eq(doc.body.classList.contains('td-dragging'), false, '过滤词在身 → 不进入拖拽');

  reset();
  state.activeTags = ['情绪/正面'];
  startOn(2);
  moveTo(120, 105);
  eq(doc.body.classList.contains('td-dragging'), false, '标签筛选态 → 不进入拖拽');

  console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
}

function flushRaf() {
  const item = rafQueue.shift();
  if (item) item.fn();
}

function document_dragging() {
  return doc.body.classList.contains('td-dragging');
}

main();
