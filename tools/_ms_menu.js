// 多选右键菜单与批量动作的一次性回归：真实执行 app-wire.js / nodemulti.js /
// ctxmenu-nodes.js / ctxmenu-actions.js / ctxmenu-move.js / movecommit.js 六个源码文件，
// 断言「右键落在哪、菜单出哪一份、点了之后 api 收到什么」。
//
// 不用浏览器：最小 DOM stub，跑的是真代码（沿用 _td_drag.js / _at_drag.js 的路子）。
// 用法：node tools/_ms_menu.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');

/* ---------------- 最小 DOM stub ---------------- */
function klass(initial) {
  const set = new Set(initial ? String(initial).split(/\s+/).filter(Boolean) : []);
  return {
    add: (...n) => n.forEach((x) => set.add(x)),
    remove: (...n) => n.forEach((x) => set.delete(x)),
    contains: (n) => set.has(n),
    toggle: (n, on) => { if (on === undefined ? !set.has(n) : on) set.add(n); else set.delete(n); },
    _set: set,
  };
}

function hasCls(node, name) {
  return !!(node && (node.classList.contains(name)
    || String(node.className || '').split(/\s+/).includes(name)));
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
    title: '',
    disabled: false,
    offsetParent: {},
    _listeners: {},
    _parent: null,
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
    },
    addEventListener(type, fn) { (node._listeners[type] ||= []).push(fn); },
    removeEventListener(type, fn) {
      node._listeners[type] = (node._listeners[type] || []).filter((x) => x !== fn);
    },
    dispatch(type, event) { (node._listeners[type] || []).slice().forEach((fn) => fn(event)); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest() { return null; },
    getBoundingClientRect() { return { top: 0, bottom: 30, left: 0, right: 200, height: 30 }; },
  };
  // 真实 DOM 里 textContent = '' 连子节点一起清掉；目标选择器每次重画都靠这一下，
  // 否则折叠/搜索之后旧行会一茬一茬地留在列表里。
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

/* ---------------- 树：工作/周报/月报/生活/读书/摘抄/归档 + 一个隐藏行 + 一个附件行 ---------------- */
function row(id, name, extraCls) {
  const node = makeEl('div');
  node.className = `node${extraCls ? ` ${extraCls}` : ''}`;
  node.dataset.id = String(id);
  node.dataset.name = name;
  return node;
}

const row1 = row(1, '工作');
const row11 = row(11, '周报');
const row12 = row(12, '月报');
const row2 = row(2, '生活');
const row3 = row(3, '读书');
const row31 = row(31, '摘抄');
const row5 = row(5, '归档');
const hidden = row(6, '藏起来');           // offsetParent === null：范围选不能带上它
hidden.offsetParent = null;
const att = row(99, '读书笔记.pdf', 'att-inline-row');
const rows = [row1, row11, row12, row2, row3, row31, row5, hidden];

const treeEl = makeEl('div');
treeEl.id = 'tree';
treeEl.querySelectorAll = (sel) => (sel === '.node:not(.att-inline-row)' ? rows : []);

/* ---------------- 假 store ---------------- */
const parentOf = new Map([
  [1, null], [11, 1], [12, 1],
  [2, null],
  [3, null], [31, 3],
  [5, null], [6, null],
]);
const nodes = new Map([
  [1, { id: 1, name: '工作', is_starred: true }],
  [11, { id: 11, name: '周报', is_starred: false }],
  [12, { id: 12, name: '月报', is_starred: false }],
  [2, { id: 2, name: '生活', is_starred: true }],
  [3, { id: 3, name: '读书', is_starred: false }],
  [31, { id: 31, name: '摘抄', is_starred: false }],
  [5, { id: 5, name: '归档', is_starred: false }],
  [6, { id: 6, name: '藏起来', is_starred: false }],
]);
const tree = [
  { id: 1, name: '工作', children: [{ id: 11, name: '周报', children: [] }, { id: 12, name: '月报', children: [] }] },
  { id: 2, name: '生活', children: [] },
  { id: 3, name: '读书', children: [{ id: 31, name: '摘抄', children: [] }] },
  { id: 5, name: '归档', children: [] },
];
const state = { parentOf, currentId: null, selectedId: null, sideView: 'tree', tree, activeTags: [] };
const store = {
  get: () => state,
  nodeOf: (id) => nodes.get(Number(id)) || null,
  childrenOf: (id) => [...parentOf.entries()].filter(([, p]) => p === id).map(([c]) => nodes.get(c)),
  pathNames: (id) => {
    const out = [];
    let cur = id;
    let guard = 0;
    while (cur !== undefined && cur !== null && guard < 50) {
      const node = nodes.get(cur);
      if (node) out.unshift(node.name);
      cur = parentOf.get(cur);
      guard += 1;
    }
    return out;
  },
};

/* ---------------- 组装 window / document ---------------- */
const doc = { body: makeEl('body'), documentElement: makeEl('html'), createElement: makeEl };
const win = { Garden: {}, document: doc, console };

/* ---------------- 被测代码依赖的部件 ---------------- */
const calls = [];
const toasts = [];
const copied = [];
const counters = { reload: 0, render: 0, star: 0, fav: 0, navigate: 0 };
let lastDlg = null;
let ctxResolver = null;

const G = win.Garden;
G.icons = { html: () => '', fill: () => {} };   // 图标模块只出 SVG，测试不关心
G.store = store;
G.shell = { dom: { tree: treeEl }, view: { navigate() { counters.navigate += 1; }, renderCrumbs() {}, jumpTo() {}, select() {} } };
G.api = {
  api: {
    move: (id, parentId, index) => {
      calls.push({ kind: 'move', ids: [id], parentId, index });
      return Promise.resolve({ id });
    },
    moveMany: (ids, parentId, index) => {
      calls.push({ kind: 'moveMany', ids, parentId, index });
      return Promise.resolve({ moved: ids.length });
    },
    removeMany: (ids) => {
      calls.push({ kind: 'removeMany', ids });
      return Promise.resolve({ removed: ids.length });
    },
    starMany: (ids, starred) => {
      calls.push({ kind: 'starMany', ids, starred });
      return Promise.resolve({ ids });
    },
  },
};
G.ui = {
  el: (tag, cls, text) => {
    const node = makeEl(tag);
    node.className = cls || '';
    node.classList = klass(cls);
    node.textContent = text === undefined || text === null ? '' : String(text);
    return node;
  },
  toast: (msg) => { toasts.push(msg); },
};
G.appdata = { reloadTree: () => { counters.reload += 1; return Promise.resolve(true); } };
G.appside = {
  renderTree: () => { counters.render += 1; },
  refreshStar: () => { counters.star += 1; },
  renderFavView: () => { counters.fav += 1; },
};
G.ctxmenu = {
  init() {},
  close() {},
  bind(el, resolver) { ctxResolver = resolver; },
};
G.encryption = null;
G.ctxmenuBlank = { items: () => [{ id: 'blank', label: '空白处' }] };
G.apptags = { applyTags() {} };
G.appdata.loadTags = () => Promise.resolve({});

G.ctxmenuDialog = {
  open(conf) {
    const body = G.ui.el('div', 'ctxdlg-body');
    body.querySelectorAll = (sel) => (sel === '.pick'
      ? body.children.filter((each) => hasCls(each, 'pick'))
      : []);
    const okBtn = G.ui.el('button', 'btn primary');
    okBtn.disabled = !!conf.okDisabled;
    lastDlg = { conf, body, okBtn, closed: 0 };
    return { body, okBtn, close: () => { lastDlg.closed += 1; } };
  },
};

const navigatorStub = {
  clipboard: { writeText: (text) => { copied.push(text); return Promise.resolve(); } },
};

/* ---------------- 加载真源码 ---------------- */
function load(src) {
  return new Function(
    'window', 'document', 'navigator', 'setTimeout', 'clearTimeout', 'console', src,
  );
}
const args = [win, doc, navigatorStub, setTimeout, clearTimeout, console];

load(JS('components/nodemulti.js'))(...args);
load(JS('components/movecommit.js'))(...args);
load(JS('components/scope-picker.js'))(...args);
load(JS('components/ctxmenu-move.js'))(...args);
load(JS('components/ctxmenu-node.js'))(...args);
load(JS('components/ctxmenu-actions.js'))(...args);
load(JS('components/ctxmenu-nodes.js'))(...args);
load(JS('app-wire.js'))(...args);

G.nodemulti.bind({ treeEl });
G.appwire.initCtx();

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

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const SEP = (item) => !!(item && item.sep);
const withRun = (items) => items.filter((item) => !SEP(item) && !item.disabled);
const offItems = (items) => items.filter((item) => !SEP(item) && item.disabled);
const labels = (items) => withRun(items).map((item) => item.label);

/* 右键落点：模拟 ctxmenu 交给 resolver 的那一个 event */
function ctxOn(targetRow) {
  return ctxResolver({ target: { closest: () => targetRow } });
}

/* 目标行现在长在 .pick-tree 里（外面多了一个吸顶搜索框），且默认只展开第一层 */
function pickTree(dlg) {
  return dlg.body.children.find((each) => hasCls(each, 'pick-tree'));
}

function pickRow(dlg, name) {
  const tree = pickTree(dlg);
  return tree
    ? tree.children.find((each) => each.children.some((x) => x.textContent === name))
    : undefined;
}

/* 点箭头展开一层：深层目标默认折着，得先下钻才看得见 */
function expandRow(dlg, name) {
  const row = pickRow(dlg, name);
  const caret = row.children.find((x) => hasCls(x, 'pc'));
  caret.dispatch('click', { stopPropagation() {} });
}

/* 搜索：给吸顶框喂关键字，命中项连同祖先链留下，且全部展开 */
function searchDlg(dlg, q) {
  const bar = dlg.body.children.find((each) => hasCls(each, 'pick-search'));
  const input = bar.children[0];
  input.value = q;
  input.dispatch('input', {});
}

function reset() {
  calls.length = 0;
  toasts.length = 0;
  copied.length = 0;
  counters.reload = 0;
  counters.render = 0;
  counters.star = 0;
  counters.fav = 0;
  counters.navigate = 0;
  lastDlg = null;
  G.nodemulti.clear();
  state.selectedId = null;
  state.currentId = null;
}

(async function main() {
  /* ========== 一、多选菜单长什么样 ========== */
  console.log('多选菜单结构');
  const list3 = [nodes.get(1), nodes.get(2), nodes.get(3)];
  const menu3 = G.ctxmenuNodes.items(list3);
  eq(menu3.filter((item) => !SEP(item)).length, 10, '10 个可读项（6 可用 + 4 置灰）');
  eq(withRun(menu3).length, 6, '只有 6 项真能点');
  eq(offItems(menu3).length, 4, '其余 4 项置灰');
  eq(labels(menu3), [
    '移动到…（3 项）', '导出（3 项）', '收藏（3 项）', '复制路径（3 条）', '复制引用名（3 条）', '放入回收站（3 项）',
  ], '可用项的文案都带上真数');

  const reasons = offItems(menu3).map((item) => item.why);
  eq(reasons.length, 4, '置灰项各有一条理由');
  eq(reasons.every((why) => typeof why === 'string' && why.length > 6), true, '理由都写成了人话，不是空串');
  eq(offItems(menu3).every((item) => item.run === undefined), true, '置灰项没有 run——点了不会误触');

  const allStar = G.ctxmenuNodes.items([nodes.get(1), nodes.get(2)]);
  eq(allStar.find((item) => item.id === 'star').label, '取消收藏（2 项）', '全星时反过来说「取消收藏」');
  eq(G.ctxmenuNodes.items([nodes.get(1), nodes.get(3)]).find((item) => item.id === 'star').label,
    '收藏（2 项）', '混选（有星有非星）时是「收藏」');

  /* ========== 二、批量动作真打到 api ========== */
  console.log('收藏 / 删除 / 复制');
  reset();
  const starItem = G.ctxmenuNodes.items([nodes.get(1), nodes.get(2)]).find((item) => item.id === 'star');
  starItem.run();
  await tick();
  eq(calls, [{ kind: 'starMany', ids: [1, 2], starred: false }], '全星组点一次 → starMany(ids, false)');
  eq([counters.reload, counters.render, counters.star], [1, 1, 1], '星标会改排序：重拉 + 重画 + 刷☆');
  eq(toasts.slice(-1), ['已取消收藏 2 项'], 'toast 说清动了几项');

  reset();
  const starItem2 = G.ctxmenuNodes.items([nodes.get(1), nodes.get(3)]).find((item) => item.id === 'star');
  starItem2.run();
  await tick();
  eq(calls, [{ kind: 'starMany', ids: [1, 3], starred: true }], '混选点一次 → 整体变收藏');

  reset();
  G.ctxmenuNodes.items(list3).find((item) => item.id === 'trash').run();
  await tick();
  eq(calls.length, 0, '3 项删除先弹确认，不直接动');
  eq(lastDlg.conf.title, '将 3 项放入回收站？', '确认框写清项数');
  lastDlg.conf.onOk(() => { lastDlg.closed += 1; });
  await tick();
  eq(calls, [{ kind: 'removeMany', ids: [1, 2, 3] }], '确认后一次 removeMany，不是循环三次');
  eq(lastDlg.closed, 1, '确认后框自己关掉');
  eq(toasts.slice(-1), ['已把 3 项放入回收站'], 'toast 报项数');

  reset();
  G.ctxmenuNodes.items([nodes.get(5)]).find((item) => item.id === 'trash').run();
  await tick();
  eq(lastDlg, null, '1 项删除不弹确认（与菜单里点单个的老手感一致）');
  eq(calls, [{ kind: 'removeMany', ids: [5] }], '1 项也走同一个端点');

  reset();
  G.ctxmenuNodes.items([nodes.get(11), nodes.get(3)]).find((item) => item.id === 'copyPath').run();
  await tick();
  eq(copied, ['工作 / 周报\n读书'], '复制路径：一次复制、换行拼接');

  reset();
  G.ctxmenuNodes.items(list3).find((item) => item.id === 'copyRef').run();
  await tick();
  eq(copied, ['[[工作]]\n[[生活]]\n[[读书]]'], '复制引用名：一行一个 wiki 链接');

  /* ========== 三、批量移动到目标 ========== */
  console.log('批量移动');
  reset();
  G.ctxmenuNodes.items([nodes.get(11), nodes.get(12)]).find((item) => item.id === 'move').run();
  eq(lastDlg.conf.title, '移动 2 项', '弹层标题写项数，不是「移动「XX」」');
  eq(pickRow(lastDlg, '工作').classList.contains('off'), true, '父级「工作」= 整组的当前归属 → 不可选');
  eq(pickRow(lastDlg, '周报'), undefined, '默认只展开第一层：深层节点先折着，列表才短得下来');
  expandRow(lastDlg, '工作');
  eq(pickRow(lastDlg, '周报').classList.contains('off'), true, '组内成员自身不可选');
  eq(pickRow(lastDlg, '生活').classList.contains('off'), false, '别的文件夹可选');
  eq(pickRow(lastDlg, '根目录').classList.contains('off'), false, '批量移动仍可落到根目录');

  pickRow(lastDlg, '生活').dispatch('click');
  lastDlg.conf.onOk(() => { lastDlg.closed += 1; });
  await tick();
  eq(calls, [{ kind: 'moveMany', ids: [11, 12], parentId: 2, index: undefined }],
    '提交走 moveMany，index 不传 = 追加末尾（与右键单个同口径）');
  eq(counters.reload, 1, '搬完重拉一次树');
  eq(G.nodemulti.size(), 0, '搬完清空多选——不然菜单会停在一个已经过期的选择上');

  reset();
  G.ctxmenuMove.open(nodes.get(1));
  eq(lastDlg.conf.title, '移动 工作', '单个节点标题直接写名字，不套「」——挨着数字会看成方括号');
  eq(pickRow(lastDlg, '工作').classList.contains('off'), true, '单个移动：自身禁选');
  eq(pickRow(lastDlg, '生活').classList.contains('off'), false, '单个移动：非子孙可选');
  expandRow(lastDlg, '工作');
  eq(pickRow(lastDlg, '周报').classList.contains('off'), true, '单个移动：子级仍禁选（旧语义没被泛化改坏）');

  reset();
  G.ctxmenuNodes.items([nodes.get(11), nodes.get(31)]).find((item) => item.id === 'move').run();
  eq(pickRow(lastDlg, '工作').classList.contains('off'), false,
    '两个成员的父级不同 → 谁的「当前归属」都不是，故不标已在此处');

  /* ========== 三·五、跨层找目标：搜索 ========== */
  console.log('搜索定位');
  reset();
  G.ctxmenuMove.open(nodes.get(1));
  eq(pickRow(lastDlg, '摘抄'), undefined, '准备：摘抄折在「读书」里，默认看不见');
  searchDlg(lastDlg, '摘抄');
  eq(pickRow(lastDlg, '摘抄') !== undefined, true, '搜深层节点 → 直接捞出来，不用逐层点箭头');
  eq(pickRow(lastDlg, '读书') !== undefined, true, '祖先链一并留下，命中项有路径可循');
  eq(pickRow(lastDlg, '工作'), undefined, '不命中的同层节点让位');
  eq(pickRow(lastDlg, '根目录') !== undefined, true, '根目录固定第一行，搜索时照样能选');

  searchDlg(lastDlg, '不存在的名字');
  eq(pickTree(lastDlg).children.length, 2, '搜不到：只剩根目录行 + 一条空态提示');

  searchDlg(lastDlg, '');
  eq(pickRow(lastDlg, '摘抄'), undefined, '清空搜索 → 折叠状态原样回来（搜索不写进 open）');

  /* ========== 四、右键落点分流（真跑 app-wire 的 resolver） ========== */
  console.log('右键落点分流');
  reset();
  G.nodemulti.only(1);
  G.nodemulti.pick(nodes.get(3), { ctrlKey: true });
  G.nodemulti.pick(nodes.get(5), { ctrlKey: true });
  eq(G.nodemulti.size(), 3, '先 Ctrl 点出三项');
  const grouped = ctxOn(row3);
  eq(grouped.items.filter((item) => !SEP(item)).length, 10, '右键落在选中行 → 出多选菜单');
  eq(grouped.items[0].label, '移动到…（3 项）', '菜单数字与选择集一致');
  eq(grouped.mark, row3, '菜单挂在被点的那一行上');

  reset();
  G.nodemulti.only(1);
  G.nodemulti.pick(nodes.get(3), { ctrlKey: true });
  const narrowed = ctxOn(row11);
  eq(G.nodemulti.size(), 1, '右键落在选区外 → 先收窄成单选');
  eq(G.nodemulti.has(11), true, '收窄到真正被点的那一行，不是原来那一个');
  eq(narrowed.items[0].label, '重命名', '出的是单节点菜单');

  reset();
  G.nodemulti.only(1);
  const single = ctxOn(row2);
  eq(single.items[0].label, '重命名', '只选了一项时右键 → 单节点菜单（不摆一排灰的）');

  reset();
  const onAtt = ctxOn(att);
  eq(onAtt.items, [{ id: 'blank', label: '空白处' }], '附件行的 dataset.id 不是节点 id → 按空白处理');
  eq(G.nodemulti.size(), 0, '而且不感染选择集');

  /* ========== 五、movecommit：一条路管到底 ========== */
  console.log('movecommit');
  reset();
  await G.movecommit.run([7], 2, undefined, '已移动');
  eq(calls, [{ kind: 'move', ids: [7], parentId: 2, index: undefined }], '一项 → 单条接口');
  eq([counters.reload, counters.render], [1, 1], '重拉 + 重画各一次');

  reset();
  await G.movecommit.run([1, 2], null, 0, '已把 2 项移到根目录');
  eq(calls, [{ kind: 'moveMany', ids: [1, 2], parentId: null, index: 0 }], '多项 → 批量接口，index 原样透传');
  eq(toasts, ['已把 2 项移到根目录'], 'toast 由调用方给文案，movecommit 不自己编');

  reset();
  eq(await G.movecommit.run([], 2, undefined, ''), false, '空集合不打扰后端');
  eq(calls.length, 0, '空集合零调用');

  /* ---------------- 收尾 ---------------- */
  console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
