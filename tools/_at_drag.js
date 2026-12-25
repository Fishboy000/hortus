// 附件移动的一次性回归：真实执行 attachdrag.js / ctxmenu-move.js（连真 treedrop.js），
// 断言「拖到哪算落点、右键弹层能选谁、最后调 api 传了什么」。
//
// 不用浏览器：最小 DOM/事件 stub，跑的是真代码（沿用 _td_dom.js / _td_drag.js 的路子）。
// 用法：node tools/_at_drag.js   （退出码 0 = 全过）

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

function hasCls(node, name) {
  return (node.className || '').split(/\s+/).includes(name) || node.classList.contains(name);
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
    disabled: false,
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
    setAttribute() {},
    removeAttribute() {},
    getAttribute() { return null; },
    cloneNode() {
      const copy = makeEl(tag);
      copy.className = node.className;
      copy.dataset = Object.assign({}, node.dataset);
      return copy;
    },
    getBoundingClientRect() { return node._rect; },
  };
  // 真实 DOM 里 textContent = '' 连子节点一起清；目标选择器每次重画都靠这一下，
  // 否则折叠/搜索之后旧行会一茬一茬留在列表里，断言就会读到上一轮的行。
  let text = '';
  Object.defineProperty(node, 'textContent', {
    get: () => text,
    set: (v) => {
      text = v === null || v === undefined ? '' : String(v);
      if (!text) { node.children = []; node.childElementCount = 0; }
    },
    enumerable: true,
  });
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

/* ---------------- 树：三个节点行（30px 一行）+ 一个附件组 ---------------- */
const ROW_H = 30;
function row(id, name, top) {
  const node = makeEl('div');
  node.className = 'node';
  node.dataset.id = String(id);
  node.dataset.name = name;
  node._rect = rect(top, top + ROW_H, 0, 200);
  return node;
}

/* 真 DOM 的 getBoundingClientRect 一定带 width/height；幽灵行按它定宽，
   这里也照实给，否则算出来是 undefinedpx，量出来的东西永远对不上 */
function rect(top, bottom, left, right) {
  return { top, bottom, left, right, width: right - left, height: bottom - top };
}

const rows = [
  row(1, '工作', 0),      // 0-30
  row(11, '周报', 30),    // 30-60
  row(2, '生活', 60),     // 60-90：附件的当前归属
  row(3, '读书', 90),     // 90-120
];
const treeEl = makeEl('div');
treeEl.id = 'tree';
treeEl._rect = rect(0, 300, 0, 220);
// rowAt 的选择器是「节点行，排掉附件 / 引用行」；组选择器则不该返回节点行
treeEl.querySelectorAll = (sel) => (String(sel).includes('group') ? [] : rows);

/* 附件行（att-inline-row）：既能被拖，也绝不能当落点 */
function attRow(id, name, nodeId, top) {
  const node = makeEl('div');
  node.className = 'node att-inline-row';
  node.dataset.name = name;
  node._rect = rect(top, top + 40, 0, 200);
  return { node, item: { id, name, node_id: nodeId, exists: true, rel: `${name}` } };
}

/* ---------------- 假 store ---------------- */
const parentOf = new Map([[1, null], [11, 1], [2, null], [3, null]]);
const nodes = new Map([
  [1, { id: 1, name: '工作' }],
  [11, { id: 11, name: '周报' }],
  [2, { id: 2, name: '生活' }],
  [3, { id: 3, name: '读书' }],
]);
const tree = [
  { id: 1, name: '工作', children: [{ id: 11, name: '周报', children: [] }] },
  { id: 2, name: '生活', children: [] },
  { id: 3, name: '读书', children: [] },
];
const state = { parentOf, activeTags: [], filterQ: '', tree };
const store = {
  get: () => state,
  nodeOf: (id) => nodes.get(Number(id)) || null,
  childrenOf: (id) => [...parentOf.entries()].filter(([, p]) => p === id).map(([c]) => nodes.get(c)),
  kidsOfFolder: (id) => {
    if (id === null) return tree;
    return [];
  },
};

/* ---------------- 组装 window / document ---------------- */
const doc = bus({ body: makeEl('body'), documentElement: makeEl('html') });
doc.getElementById = (id) => {
  if (id === 'tree') return treeEl;
  if (id === 'crumbs') return crumbsEl;
  return null;
};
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
const toasts = [];
let counts = 0;
let ofCalls = 0;
let closed = 0;
let lastDlg = null;

const G = win.Garden;
G.icons = { html: () => '', fill: () => {} };   // 图标模块只出 SVG，测试不关心
G.store = store;
G.api = {
  api: {
    move: (id, parentId) => { calls.push({ kind: 'node', id, parentId }); return Promise.resolve({ id }); },
    attachmentsMove: (id, nodeId, mode) => {
      calls.push({ kind: 'att', id, nodeId, mode });
      return Promise.resolve({ id, node_id: nodeId, mode });
    },
    attachmentsOf: (id) => {
      ofCalls += 1;
      return Promise.resolve({
        items: [{ id: 'att_9', name: '河床.jpg', node_id: id, exists: true, suffix: 'jpg', rel: '河床.jpg' }],
      });
    },
    attachmentsOpen: () => Promise.resolve({}),
  },
};
// 正文附件区用到的两个小依赖：媒体判定与 sessionStorage 包装
G.markdownMedia = { isImage: () => false, isVideo: () => false };
G.persist = { readSession: (k, d) => d, writeSession() {} };
// 真 ui.js 的 el(tag, cls, text)：class 走 className，text 走 textContent
G.ui = {
  el: (tag, cls, text) => {
    const node = makeEl(tag);
    node.className = cls || '';
    node.textContent = text === undefined || text === null ? '' : String(text);
    return node;
  },
  toast: (msg) => { toasts.push(msg); },
};
G.ctxmenu = { close() {} };
G.appdata = { refreshAttachmentCounts: () => { counts += 1; return Promise.resolve(); } };
G.ctxmenuDialog = {
  open(conf) {
    const body = G.ui.el('div', 'ctxdlg-body');
    body.querySelectorAll = (sel) => (sel === '.pick'
      ? body.children.filter((each) => hasCls(each, 'pick'))
      : []);
    const okBtn = G.ui.el('button', 'btn primary');
    okBtn.disabled = !!conf.okDisabled;
    lastDlg = { conf, body, okBtn };
    return { body, okBtn, close: () => { closed += 1; } };
  },
};

function load(src) {
  return new Function(
    'window', 'document', 'setTimeout', 'clearTimeout',
    'requestAnimationFrame', 'cancelAnimationFrame', 'getComputedStyle', src,
  );
}
const args = [win, doc, win.setTimeout, win.clearTimeout,
  win.requestAnimationFrame, win.cancelAnimationFrame, win.getComputedStyle];

load(JS('components/treedrop.js'))(...args);
load(JS('components/attachdrag.js'))(...args);
load(JS('components/scope-picker.js'))(...args);
load(JS('components/ctxmenu-move.js'))(...args);
load(JS('views/attachview.js'))(...args);        // 正文附件区的卡片也挂同一套拖拽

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

/* 面包屑：家在左，当前层在最右。附件组只画当前层，所以「上一层」只能落在这些条目上 */
function crumb(id, name, left, right, current) {
  const node = makeEl('span');
  node.className = `crumb${current ? ' current' : ''}`;
  if (current) node.classList.add('current');
  node.dataset.id = id;
  node.textContent = name;
  node._rect = rect(-36, -4, left, right);
  return node;
}
const homeCrumb = crumb('', '家', 0, 20, false);
const workCrumb = crumb('1', '工作', 24, 64, false);
const weekCrumb = crumb('11', '周报', 68, 108, true);
const crumbsEl = makeEl('div');
crumbsEl.id = 'crumbs';
crumbsEl._rect = rect(-44, 0, 0, 220);
crumbsEl.querySelectorAll = (sel) => (sel === '.crumb' ? [homeCrumb, workCrumb, weekCrumb] : []);

/* 生产里路径条命中归 components/breadcrumbs.js::targetAt；这里只跑附件拖拽，
   假 DOM 上给它一份同口径的最小实现。 */
G.breadcrumbs = {
  hover() {},
  close() {},
  targetAt(x, y) {
    if (x < crumbsEl._rect.left || x > crumbsEl._rect.right
        || y < crumbsEl._rect.top || y > crumbsEl._rect.bottom) return null;
    for (const node of crumbsEl.querySelectorAll('.crumb')) {
      const r = node._rect;
      if (x < r.left || x > r.right || y < r.top || y > r.bottom) continue;
      if (hasCls(node, 'home')) return { el: node, id: null, name: '根目录' };
      const id = Number(node.dataset.id);
      if (!id) continue;
      return { el: node, id, name: node.textContent || '上一层' };
    }
    return null;
  },
};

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

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

/* 跟随指针那一层里的提示条：断言「不放」时说了什么 */
function hintBox() {
  const layer = doc.body.children.find((c) => hasCls(c, 'td-layer'));
  return layer ? layer.children.find((c) => hasCls(c, 'td-hint')) : null;
}

function reset() {
  calls.length = 0;
  toasts.length = 0;
  counts = 0;
  ofCalls = 0;
  closed = 0;
  lastDlg = null;
  doc.body.classList = klass();
  doc.body.children = [];
  doc.body._listeners = {};
  doc._listeners = {};
  rows.forEach((r) => { r.classList = klass(); });
  [[homeCrumb, false], [workCrumb, false], [weekCrumb, true]].forEach(([c, cur]) => {
    c.classList = klass();
    if (cur) c.classList.add('current');          // current 是面包屑自己画的，重置后要补回来
  });
  rafQueue.length = 0;
}

/* ================= A. 附件拖拽 ================= */
async function dragCases() {
  console.log('拖拽：阈值与拖起');
  reset();
  const att = attRow('att_1', '报销单.pdf', 2, 120);
  G.attachdrag.attach(att.node, att.item);

  att.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 102, 137));      // 位移 2px
  eq(doc.body.classList.contains('td-dragging'), false, '位移 2px → 还不算拖拽');
  win.dispatch('pointerup', pe('pointerup', 0, 0));
  await flush();
  eq(calls.length, 0, '只是点了一下 → 不发请求（附件行点击是打开文件）');

  console.log('拖拽：拖起与幽灵行');
  reset();
  att.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 120, 20));        // 越过阈值
  eq(doc.body.classList.contains('td-dragging'), true, '位移过 5px → 进入拖拽态');
  eq(att.node.classList.contains('td-src'), true, '源行淡出');
  const layer = doc.body.children.find((c) => hasCls(c, 'td-layer'));
  eq(!!layer, true, '插入了跟随指针的 .td-layer');
  eq(!!(layer && layer.children.find((c) => hasCls(c, 'td-ghost'))), true,
    '幽灵行已生成');

  console.log('拖拽：落点判定');
  eq(rows[0].classList.contains('td-into'), true, '落在「工作」整行 → 高亮成目标');
  const hint = layer.children.find((c) => hasCls(c, 'td-hint'));
  eq(hint.textContent, '附件归到「工作」', '提示条说明归到哪个节点');

  win.dispatch('pointermove', pe('pointermove', 120, 135));       // 附件组区域：没有节点行
  eq(doc.body.classList.contains('td-no-drop'), true, '落在附件行/附件组 → 不许放');
  eq(rows[0].classList.contains('td-into'), false, '离开后旧目标取消高亮');

  win.dispatch('pointermove', pe('pointermove', 120, 400));       // 树外
  eq(doc.body.classList.contains('td-no-drop'), true, '落在树外 → 不许放');

  win.dispatch('pointermove', pe('pointermove', 120, 75));        // 「生活」= 当前归属
  eq(doc.body.classList.contains('td-no-drop'), true, '落在附件当前归属节点 → 不用动');

  console.log('拖拽：落位提交');
  win.dispatch('pointermove', pe('pointermove', 120, 20));
  eq(doc.body.classList.contains('td-no-drop'), false, '回到有效目标 → 恢复可放');

  let swallowed = false;
  win.dispatch('pointerup', pe('pointerup', 120, 20));
  doc.dispatch('click', pe('click', 120, 20, { preventDefault() { swallowed = true; } }));
  await flush();
  eq(calls.length, 1, '松手后发一次移动请求');
  eq(calls[0], { kind: 'att', id: 'att_1', nodeId: 1, mode: 'relocate' },
    '调 attachments_move：附件 → 工作，mode=relocate（文件跟着搬）');
  eq(swallowed, true, '松手后紧跟的 click 被吞掉，不会顺带打开文件');
  eq(counts, 1, '成功后刷一次附件计数（徽标 + 附件组 + 总览）');
  eq(toasts, ['已把「报销单.pdf」移到「工作」'], 'toast 说清去向');
  eq(doc.body.classList.contains('td-dragging'), false, '收摊后拖拽态清掉');
  eq(att.node.classList.contains('td-src'), false, '源行淡出也清掉');

  console.log('拖拽：Esc 取消');
  reset();
  att.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 120, 20));
  doc.dispatch('keydown', { key: 'Escape', preventDefault() {}, stopPropagation() {} });
  await flush();
  eq(calls.length, 0, 'Esc 收摊 → 不发请求');
  eq(doc.body.classList.contains('td-dragging'), false, 'Esc 后拖拽态清掉');

  console.log('拖拽：离线附件不挂');
  reset();
  const dead = attRow('att_2', '旧照片.jpg', 2, 160);
  dead.item.exists = false;
  G.attachdrag.attach(dead.node, dead.item);
  dead.node.dispatch('pointerdown', pe('pointerdown', 100, 175));
  win.dispatch('pointermove', pe('pointermove', 120, 20));
  eq(doc.body.classList.contains('td-dragging'), false, '离线附件（exists=false）不进入拖拽');
  win.dispatch('pointerup', pe('pointerup', 0, 0));
  await flush();
}

/* ================= B. 面包屑：往上一层 ================= */
/* 附件挂在「周报」(11)，它的父是「工作」(1)。附件组只在 11 这一层画，
   所以树里根本没有 1 的行——往上一层只能落在路径条上。 */
async function crumbCases() {
  console.log('面包屑：往上一层');
  reset();
  const up = attRow('att_3', '合同.docx', 11, 140);
  G.attachdrag.attach(up.node, up.item);
  up.node.dispatch('pointerdown', pe('pointerdown', 100, 155));
  win.dispatch('pointermove', pe('pointermove', 60, -20));       // 落在「工作」这一级
  eq(workCrumb.classList.contains('td-into'), true, '祖先节点高亮成目标');
  eq(doc.body.classList.contains('td-no-drop'), false, '面包屑上的节点可放');

  win.dispatch('pointermove', pe('pointermove', 90, -20));       // 当前层「周报」
  eq(doc.body.classList.contains('td-no-drop'), true, '归属就是当前层 → 不放（挪回原处没有意义）');
  eq(weekCrumb.classList.contains('td-into'), false, '不放时不画落点高亮');
  eq(hintBox().textContent, '已在这一层', '并用提示说明为什么不能放');
  eq(workCrumb.classList.contains('td-into'), false, '离开后旧目标取消高亮');

  win.dispatch('pointermove', pe('pointermove', 8, -20));        // 家图标
  eq(doc.body.classList.contains('td-no-drop'), true, '根目录挂不了附件 → 不许放');

  win.dispatch('pointermove', pe('pointermove', 60, -20));
  win.dispatch('pointerup', pe('pointerup', 60, -20));
  await flush();
  eq(calls[0], { kind: 'att', id: 'att_3', nodeId: 1, mode: 'relocate' },
    '松手后归到「工作」：附件从周报上移到工作');
  eq(toasts, ['已把「合同.docx」移到「工作」'], 'toast 说清去向');
  eq(workCrumb.classList.contains('td-into'), false, '收摊后面包屑高亮也清掉');
}

/* ================= B2. 面包屑的当前层：升到本层 ================= */
/* 正文附件区里既有本层的卡片、也有归属在更深一层的。后者拖到当前层这一格，
   语义是「升到本层」，必须接；前者原地一圈没意义，只提示原因。 */
async function currentCases() {
  console.log('当前层：归属在别处的卡片可以升上来');
  reset();
  const up = attRow('att_4', '花间麟崽.jpg', 2, 140);        // 归属「生活」，当前层是「周报」
  G.attachdrag.attach(up.node, up.item);
  up.node.dispatch('pointerdown', pe('pointerdown', 100, 155));
  win.dispatch('pointermove', pe('pointermove', 90, -20));      // 当前层「周报」
  eq(doc.body.classList.contains('td-no-drop'), false, '归属不是当前层 → 可以放');
  eq(weekCrumb.classList.contains('td-into'), true, '当前层这一格高亮成目标');
  eq(hintBox().textContent, '附件归到「周报」', '提示说清归到当前层');

  win.dispatch('pointerup', pe('pointerup', 90, -20));
  await flush();
  eq(calls[0], { kind: 'att', id: 'att_4', nodeId: 11, mode: 'relocate' },
    '提交 attachments_move：附件从「生活」升到「周报」');
  eq(toasts, ['已把「花间麟崽.jpg」移到「周报」'], 'toast 说清去向');
  eq(weekCrumb.classList.contains('td-into'), false, '收摊后当前层高亮也清掉');

  console.log('当前层：无归属的老记录可以被认领');
  reset();
  const orphan = attRow('att_5', '未归属.mp4', null, 140);    // node_id 为空：只靠 attachment_ids 挂着
  G.attachdrag.attach(orphan.node, orphan.item);
  orphan.node.dispatch('pointerdown', pe('pointerdown', 100, 155));
  win.dispatch('pointermove', pe('pointermove', 90, -20));
  eq(doc.body.classList.contains('td-no-drop'), false, 'node_id 为空 → 可以归到当前层');
  win.dispatch('pointerup', pe('pointerup', 90, -20));
  await flush();
  eq(calls[0], { kind: 'att', id: 'att_5', nodeId: 11, mode: 'relocate' }, '补上归属');
}

/* ================= C. 右键「移动到…」 ================= */
/* 行现在长在 .pick-tree 里（上面多了吸顶搜索框），且默认只展开第一层 */
function pickTree(dlg) {
  return dlg.body.children.find((each) => hasCls(each, 'pick-tree'));
}

function rowOf(dlg, name) {
  const tree = pickTree(dlg);
  return tree ? tree.children.find((each) => each.children.some((c) => c.textContent === name)) : undefined;
}

function expandRow(dlg, name) {
  const row = rowOf(dlg, name);
  const caret = row.children.find((x) => hasCls(x, 'pc'));
  caret.dispatch('click', { stopPropagation() {} });
}

async function menuCases() {
  console.log('右键：附件的目标列表');
  reset();
  G.ctxmenuMove.openAttachment({ id: 'att_1', name: '报销单.pdf', node_id: 2 });
  eq(!!lastDlg, true, '弹层已打开');
  eq(lastDlg.conf.title, '移动附件 报销单.pdf', '标题点名是附件，且不套「」——挨着文件名会看成方括号');
  eq(pickTree(lastDlg).childElementCount, 3, '三个文件夹各一行，且没有「根目录」');
  const pickOff = pickTree(lastDlg).children.filter((c) => hasCls(c, 'off'));
  eq(pickOff.map((c) => c.children.filter((x) => x.tagName === 'SPAN')[2].textContent), ['生活'],
    '只有当前归属「生活」不可选（附件不受「自身子孙」那条规则牵连）');

  console.log('右键：选中并提交');
  eq(lastDlg.okBtn.disabled, true, '还没选目标时「移动到此处」是灰的');
  const work = rowOf(lastDlg, '工作');
  work.dispatch('click', pe('click', 0, 0));
  eq(hasCls(work, 'on'), true, '选中行打上 on');
  eq(lastDlg.okBtn.disabled, false, '选中后按钮可点');
  lastDlg.conf.onOk(() => { closed += 1; });
  await flush();
  eq(calls[0], { kind: 'att', id: 'att_1', nodeId: 1, mode: 'relocate' },
    '提交 attachments_move：附件 → 工作，mode=relocate');
  eq(closed, 1, '成功后才关弹层');
  eq(counts, 1, '提交后刷一次附件计数');
  eq(toasts, ['已把「报销单.pdf」移到「工作」'], 'toast 说清去向');

  console.log('右键：节点移动仍然出现根目录 + 禁自身与子孙');
  reset();
  G.ctxmenuMove.open({ id: 1, name: '工作' }, {});
  const hasRoot = pickTree(lastDlg).children.some((c) => c.children.some((x) => x.textContent === '根目录'));
  eq(hasRoot, true, '节点移动可以落到根目录');
  eq(pickTree(lastDlg).childElementCount, 4, '根目录 + 三个顶层节点行（深层默认折着）');
  expandRow(lastDlg, '工作');
  const offNames = pickTree(lastDlg).children
    .filter((c) => hasCls(c, 'off'))
    .map((c) => c.children.filter((x) => x.tagName === 'SPAN')[2].textContent);
  eq(offNames, ['工作', '周报'], '自身与自己的子级都禁选');
}

/* ================= D. 正文附件区的卡片 ================= */
/* 预览区末尾的 .md-attach 卡片（views/attachview.js::card）也挂 attachdrag，
   所以从正文拖着卡片往左树走，判据与树内附件行完全一致 */
async function bodyCases() {
  console.log('正文附件区：卡片也能拖');
  reset();
  const host = makeEl('div');
  G.attachview.bind(host);
  await G.attachview.load({ id: 2, name: '出发露营' });
  const sec = host.children.find((c) => hasCls(c, 'md-attach'));
  eq(!!sec, true, '正文末尾补上了附件区');
  eq(ofCalls, 1, '正文附件区只请求一次');
  const grid = sec.children.find((c) => hasCls(c, 'att-grid'));
  const card = grid.children[0];
  eq(!!card && hasCls(card, 'att-item'), true, '网格里是附件卡片');

  card._rect = rect(600, 750, 300, 448);
  card.dispatch('pointerdown', pe('pointerdown', 320, 620));
  win.dispatch('pointermove', pe('pointermove', 120, 20));      // 拖到左树「工作」
  eq(card.classList.contains('td-src'), true, '卡片进入拖拽态（源卡淡出）');
  eq(rows[0].classList.contains('td-into'), true, '落点仍是树里的节点行');

  win.dispatch('pointerup', pe('pointerup', 120, 20));
  await flush();
  eq(calls[0], { kind: 'att', id: 'att_9', nodeId: 1, mode: 'relocate' },
    '从正文拖出的卡片，提交同一支 attachments_move');
  eq(ofCalls, 2, '拖走后正文附件区重画：卡片不能还留在原笔记里');
}

/* ================= E. 边界 ================= */
/* 跑一帧 rAF（自动滚动挂在 tick 上，不手动跑就测不到） */
function runFrame() {
  const q = rafQueue.splice(0, rafQueue.length);
  q.forEach((x) => x.fn());
}

/* 阈值写的是 `<= THRESHOLD` 就返回 ⇒ 正好 5px 仍是点击，6px 才算拖。
   Math.abs 两边都取，所以往左上、往右下一样能起拖；不只看横向位移。 */
async function thresholdCases() {
  console.log('边界：5px 阈值');
  reset();
  const a = attRow('att_e1', '边界.pdf', 2, 120);
  G.attachdrag.attach(a.node, a.item);
  a.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 105, 130));      // 横 5 纵 5
  eq(doc.body.classList.contains('td-dragging'), false, '位移正好 5px → 仍是点击');
  win.dispatch('pointermove', pe('pointermove', 100, 141));      // 只有纵向 6px
  eq(doc.body.classList.contains('td-dragging'), true, '纵向 6px → 起拖（不只看横向）');
  win.dispatch('pointerup', pe('pointerup', 0, 0));
  await flush();

  reset();
  const b = attRow('att_e2', '反向.pdf', 2, 120);
  G.attachdrag.attach(b.node, b.item);
  b.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 93, 135));       // 往左 7px
  eq(doc.body.classList.contains('td-dragging'), true, '往左起拖也算（Math.abs）');
  win.dispatch('pointerup', pe('pointerup', 0, 0));
  await flush();
}

/* 真机上第二根手指（或触控板误触）会更早按下另一张卡片。
   onDown 原来无条件 `drag = {...}`，把在飞的那次会话整个顶掉：
   旧的 .td-layer 没人删、旧的 tick 链还在跑（两条链叠着滚），源卡片永远淡着。 */
async function multiPointerCases() {
  console.log('边界：拖拽中又按下第二根手指');
  reset();
  const a = attRow('att_e3', '甲.jpg', 2, 120);
  const b = attRow('att_e4', '乙.jpg', 2, 160);
  G.attachdrag.attach(a.node, a.item);
  G.attachdrag.attach(b.node, b.item);
  const layers = () => doc.body.children.filter((c) => hasCls(c, 'td-layer'));

  a.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 120, 20));       // 拖起甲
  b.node.dispatch('pointerdown', pe('pointerdown', 100, 175));   // 第二根手指按住乙
  eq(layers().length, 0, '上一局被收干净（不留孤儿 .td-layer）');
  eq(a.node.classList.contains('td-src'), false, '甲的淡出跟着清掉，不会永远淡着');

  win.dispatch('pointermove', pe('pointermove', 60, -20));       // 继续拖到面包屑「工作」
  eq(layers().length, 1, '新一局只有一个跟随层（旧版这里会叠到两个）');
  eq(b.node.classList.contains('td-src'), true, '后按下的卡片成为拖拽源');
  eq(workCrumb.classList.contains('td-into'), true, '落点按新会话算');
  eq(rows[0].classList.contains('td-into'), false, '上一局的树行高亮已经清掉（不会残留）');
  win.dispatch('pointerup', pe('pointerup', 60, -20));
  await flush();
  eq(calls.length, 1, '只提交一次');
  eq(calls[0] && calls[0].id, 'att_e4', '松手提交的是最后按下的那一张（后按下者接手）');
  eq(layers().length, 0, '收摊后跟随层清空');
}

/* 触控被系统接手（切后台、来电）会发 pointercancel；Esc 之后浏览器还会补一次 pointerup。
   两条路都不能留状态、不能提交。 */
async function cancelCases() {
  console.log('边界：pointercancel 与 Esc 之后的松手');
  reset();
  const a = attRow('att_e5', '取消.pdf', 2, 120);
  G.attachdrag.attach(a.node, a.item);
  a.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 120, 20));
  win.dispatch('pointercancel', pe('pointercancel', 120, 20));
  await flush();
  eq(calls.length, 0, 'pointercancel → 不发请求');
  eq(doc.body.classList.contains('td-dragging'), false, '取消后拖拽态清掉');
  eq(doc.body.children.filter((c) => hasCls(c, 'td-layer')).length, 0, '跟随层整个移除');
  eq(a.node.classList.contains('td-src'), false, '源行恢复');

  reset();
  const b = attRow('att_e6', '逃.pdf', 2, 120);
  G.attachdrag.attach(b.node, b.item);
  b.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 120, 20));
  doc.dispatch('keydown', { key: 'Escape', preventDefault() {}, stopPropagation() {} });
  win.dispatch('pointerup', pe('pointerup', 120, 20));
  await flush();
  eq(calls.length, 0, 'Esc 收摊之后再松手也不提交');
}

/* api 层失败时返回 null：不能刷计数、不能再补一句 toast（api 已经说过） */
async function failCases() {
  console.log('边界：提交失败');
  reset();
  const real = G.api.api.attachmentsMove;
  G.api.api.attachmentsMove = () => Promise.resolve(null);
  try {
    const a = attRow('att_e7', '失败.pdf', 2, 120);
    G.attachdrag.attach(a.node, a.item);
    a.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
    win.dispatch('pointermove', pe('pointermove', 120, 20));
    win.dispatch('pointerup', pe('pointerup', 120, 20));
    await flush();
    eq(counts, 0, '失败 → 不刷附件计数（树徽标与正文都保持原样）');
    eq(toasts.length, 0, '失败 → 不补话（api 层已经 toast 过）');
    eq(doc.body.classList.contains('td-dragging'), false, '失败也已收摊');
  } finally {
    G.api.api.attachmentsMove = real;
  }
}

/* 边缘自动滚动：树是 overflow-y:auto，指针贴上下边要滚；指针在树外纵向
   （多半是拖到了面包屑上）一律不滚——旧版没这条判断，会一路滚到底还停不下来。 */
async function scrollCases() {
  console.log('边界：边缘自动滚动');
  reset();
  treeEl.scrollTop = 100;
  const a = attRow('att_e8', '滚.pdf', 2, 120);
  G.attachdrag.attach(a.node, a.item);
  a.node.dispatch('pointerdown', pe('pointerdown', 100, 135));
  win.dispatch('pointermove', pe('pointermove', 100, 10));       // 树顶 24px 内
  runFrame();
  eq(treeEl.scrollTop, 84, '指针贴树顶 → 每帧向上滚 16px');
  win.dispatch('pointermove', pe('pointermove', 100, 290));      // 树底 24px 内
  runFrame();
  eq(treeEl.scrollTop, 100, '指针贴树底 → 每帧向下滚 16px');
  win.dispatch('pointermove', pe('pointermove', 200, -20));      // 面包屑那一行、树外
  runFrame();
  eq(treeEl.scrollTop, 100, '指针在面包屑上（树外纵向）→ 不滚');
  eq(doc.body.classList.contains('td-no-drop'), true, '面包屑的空隙也不是落点');
  win.dispatch('pointerup', pe('pointerup', 200, -20));
  await flush();
  eq(calls.length, 0, '在空隙松手什么都不做');
}

/* 行里的 <img> 默认可拖：一旦浏览器接手 dragstart，pointermove 就断流，幽灵行卡在半路。
   整行拦掉，拖拽只走自己这套。正文卡片里也有 <img>，一样得拦。 */
async function dragstartCases() {
  console.log('边界：原生拖图被拦');
  reset();
  const a = attRow('att_e9', '图.png', 2, 120);
  G.attachdrag.attach(a.node, a.item);
  let prevented = 0;
  a.node.dispatch('dragstart', { preventDefault() { prevented += 1; } });
  eq(prevented, 1, '树内附件行的 dragstart 被拦');

  const host = makeEl('div');
  G.attachview.bind(host);
  await G.attachview.load({ id: 2, name: '正文' });
  const card = host.children.find((c) => hasCls(c, 'md-attach'))
    .children.find((c) => hasCls(c, 'att-grid')).children[0];
  let cardPrevented = 0;
  card.dispatch('dragstart', { preventDefault() { cardPrevented += 1; } });
  eq(cardPrevented, 1, '正文卡片的 dragstart 也被拦（卡片里同样有 <img>）');
}

/* 幽灵行是 cloneNode 出来的，脱离原容器后只能按源元素实测宽度撑开；
   正文卡片的排版全靠 .att-item 这个类（.md-attach 那套选择器在 .td-layer 里不命中）。 */
async function ghostCases() {
  console.log('边界：幽灵行尺寸');
  reset();
  const a = attRow('att_e10', '量宽.pdf', 2, 120);
  a.node._rect = rect(120, 190, 40, 338);
  G.attachdrag.attach(a.node, a.item);
  a.node.dispatch('pointerdown', pe('pointerdown', 100, 150));
  win.dispatch('pointermove', pe('pointermove', 120, 20));
  let layer = doc.body.children.find((c) => hasCls(c, 'td-layer'));
  eq(layer.children.find((c) => hasCls(c, 'td-ghost')).style.width, '298px',
    '幽灵行按源元素实宽定宽（脱离容器后不会缩水）');
  win.dispatch('pointerup', pe('pointerup', 0, 0));
  await flush();

  reset();
  const host = makeEl('div');
  G.attachview.bind(host);
  await G.attachview.load({ id: 2, name: '正文' });
  const card = host.children.find((c) => hasCls(c, 'md-attach'))
    .children.find((c) => hasCls(c, 'att-grid')).children[0];
  card._rect = rect(600, 750, 300, 448);
  card.dispatch('pointerdown', pe('pointerdown', 320, 620));
  win.dispatch('pointermove', pe('pointermove', 120, 20));
  layer = doc.body.children.find((c) => hasCls(c, 'td-layer'));
  const ghost = layer.children.find((c) => hasCls(c, 'td-ghost'));
  eq(ghost.style.width, '148px', '卡片的幽灵行同样按实宽 148px');
  eq(hasCls(ghost, 'att-item'), true, '幽灵行保留 att-item（否则脱离 .md-attach 后排版全丢）');
  win.dispatch('pointerup', pe('pointerup', 0, 0));
  await flush();
}

/* 用户在正文里看到的一排卡片，本层与更深一层的混在一起，长得一模一样，
   只有 item.node_id 能区分。所以「拖到面包屑最后一格」是两条不同的路：
   归属在别处 → 升到本层；本来就归这儿 → 原地一圈，不放。 */
async function bodyCrumbCases() {
  console.log('边界：正文卡片 → 面包屑最后一格（归属在别处）');
  reset();
  const host = makeEl('div');
  G.attachview.bind(host);
  await G.attachview.load({ id: 2, name: '出发露营' });
  const grid = host.children.find((c) => hasCls(c, 'md-attach'))
    .children.find((c) => hasCls(c, 'att-grid'));
  const card = grid.children[0];
  card._rect = rect(600, 750, 300, 448);
  card.dispatch('pointerdown', pe('pointerdown', 320, 620));
  win.dispatch('pointermove', pe('pointermove', 90, -20));       // 当前层「周报」
  eq(weekCrumb.classList.contains('td-into'), true, '拖到面包屑最后一格 → 高亮成目标');
  eq(doc.body.classList.contains('td-no-drop'), false, '归属在别处 → 可以放');
  eq(hintBox().textContent, '附件归到「周报」', '提示说清归到当前层');
  win.dispatch('pointerup', pe('pointerup', 90, -20));
  await flush();
  eq(calls[0], { kind: 'att', id: 'att_9', nodeId: 11, mode: 'relocate' },
    '提交 attachments_move：从「生活」升到「周报」');
  eq(ofCalls, 2, '拖走后正文重画');

  console.log('边界：正文卡片 → 面包屑最后一格（本来就归这儿）');
  reset();
  const host2 = makeEl('div');
  G.attachview.bind(host2);
  await G.attachview.load({ id: 11, name: '周报' });             // 卡片归属 = 当前层 11
  const card2 = host2.children.find((c) => hasCls(c, 'md-attach'))
    .children.find((c) => hasCls(c, 'att-grid')).children[0];
  card2._rect = rect(600, 750, 300, 448);
  card2.dispatch('pointerdown', pe('pointerdown', 320, 620));
  win.dispatch('pointermove', pe('pointermove', 90, -20));
  eq(doc.body.classList.contains('td-no-drop'), true, '本层卡片拖回本层 → 不放');
  eq(weekCrumb.classList.contains('td-into'), false, '不放时不画落点高亮');
  eq(hintBox().textContent, '已在这一层', '用提示解释为什么不能放');

  win.dispatch('pointermove', pe('pointermove', 60, -20));       // 再往上一级「工作」
  eq(workCrumb.classList.contains('td-into'), true, '同一张卡片拖到上一级 → 又变成可放');
  eq(doc.body.classList.contains('td-no-drop'), false, '上一级不是它的归属');
  eq(hintBox().textContent, '附件归到「工作」', '提示跟着落点改');
  win.dispatch('pointerup', pe('pointerup', 60, -20));
  await flush();
  eq(calls[0], { kind: 'att', id: 'att_9', nodeId: 1, mode: 'relocate' },
    '跨级落到「工作」：一次跳两级也照办');
}

async function main() {
  await dragCases();
  await crumbCases();
  await currentCases();
  await bodyCases();
  await menuCases();
  await thresholdCases();
  await multiPointerCases();
  await cancelCases();
  await failCases();
  await scrollCases();
  await dragstartCases();
  await ghostCases();
  await bodyCrumbCases();
  console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
}

main();
