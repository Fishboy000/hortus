// 系统文件拖入导入的一次性回归：真实执行 attachdrop.js，断言
// 「拖到哪算落点、文件夹怎么处理、最后调 api 传了什么、松手后清没清干净」。
//
// 不用浏览器：最小 DOM/事件 stub，跑的是真代码（沿用 _at_drag.js 的路子）。
// 用法：node tools/_ad_drop.js   （退出码 0 = 全过）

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
    nodeType: 1,
    className: '',
    classList: klass(),
    style: {},
    dataset: {},
    children: [],
    childElementCount: 0,
    hidden: false,
    isConnected: true,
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
    querySelectorAll() { return []; },
    closest() { return null; },
    setAttribute() {},
    removeAttribute() {},
    getBoundingClientRect() { return node._rect; },
  };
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

/* ---------------- 树 / 面包屑 / 附件面板 ---------------- */
const ROW_H = 30;
function row(id, name, top) {
  const node = makeEl('div');
  node.className = 'node';
  node.dataset.id = String(id);
  node.dataset.name = name;
  node._rect = { top, bottom: top + ROW_H, left: 0, right: 200, height: ROW_H };
  return node;
}
const rows = [
  row(1, '工作', 0),      // 0-30
  row(2, '生活', 30),     // 30-60
];
const treeEl = makeEl('div');
treeEl.id = 'tree';
treeEl._rect = { top: 0, bottom: 60, left: 0, right: 220, height: 60 };

function crumb(id, name, left, right, current) {
  const node = makeEl('span');
  node.className = `crumb${current ? ' current' : ''}`;
  if (current) node.classList.add('current');
  node.dataset.id = id;
  node.textContent = name;
  node._rect = { top: -36, bottom: -4, left, right, height: 32 };
  return node;
}
const homeCrumb = crumb('', '家', 0, 20, false);
const workCrumb = crumb('1', '工作', 24, 164, false);
const crumbsEl = makeEl('div');
crumbsEl.id = 'crumbs';
crumbsEl._rect = { top: -44, bottom: 0, left: 0, right: 220, height: 44 };
crumbsEl.querySelectorAll = (sel) => (sel === '.crumb' ? [homeCrumb, workCrumb] : []);

const panelEl = makeEl('div');
panelEl.id = 'sideAttach';
panelEl.hidden = true;
panelEl._rect = { top: 400, bottom: 700, left: 0, right: 220, height: 300 };

/* closest 映射：真机上 event.target 可能是行内的文字节点，靠 closest 上溯；
   这里只配「谁在谁的里面」这一层关系，选择器写法与 draghit.js 里逐字对应。 */
function closestMap(node, map) {
  node.closest = (sel) => (Object.prototype.hasOwnProperty.call(map, sel) ? map[sel] : null);
  return node;
}
closestMap(rows[0], { '#tree .node[data-id]': rows[0], '#tree': treeEl });
closestMap(rows[1], { '#tree .node[data-id]': rows[1], '#tree': treeEl });
closestMap(treeEl, { '#tree': treeEl });
closestMap(homeCrumb, { '#crumbs .crumb': homeCrumb, '#crumbs': crumbsEl });
closestMap(workCrumb, { '#crumbs .crumb': workCrumb, '#crumbs': crumbsEl });
closestMap(crumbsEl, { '#crumbs': crumbsEl });
closestMap(panelEl, { '#sideAttach': panelEl });

/* 树行里的文字元素：真机上 target 常是它，不是行本身 */
function rowText(owner) {
  const span = makeEl('span');
  span.className = 'nm';
  return closestMap(span, { '#tree .node[data-id]': owner, '#tree': treeEl });
}
const workText = rowText(rows[0]);
/* 正文区（不是 body/html）：target 是这种具体元素，就说明光标确实不在落点上 */
const contentEl = makeEl('div');
contentEl.id = 'content';
closestMap(contentEl, { 'main.content': contentEl });

/* 树里当前层的附件组：attachinline 写在 data-node 上的那个 id 就是归属节点。
   组头、某一条附件、行与行之间的缝都在这棵子树里，closest 都要上溯到组。 */
const groupEl = makeEl('div');
groupEl.className = 'att-group';
groupEl.dataset.node = '2';
groupEl._rect = { top: 66, bottom: 260, left: 0, right: 220, height: 194 };
const groupHead = makeEl('div');
groupHead.className = 'att-group-head';
const attRowEl = makeEl('div');
attRowEl.className = 'att-row';
for (const box of [groupEl, groupHead, attRowEl]) {
  closestMap(box, { '#tree .att-group': groupEl, '#tree': treeEl });
}

/* 「此文件夹为空」的占位卡片：空文件夹里树里就这一张，拖它上面也是这一层 */
const emptyCard = makeEl('div');
emptyCard.className = 'list-empty';
closestMap(emptyCard, { '#tree': treeEl });

/* 「最近访问 / 收藏」列表：行自带 data-id，拖上哪篇就归哪篇。
   矩形放在附件面板（400-700）下面，别把面板的落点抢了。 */
const sideRow = makeEl('div');
sideRow.className = 'side-row';
sideRow.dataset.id = '2';
sideRow.dataset.name = '生活';
sideRow._rect = { top: 720, bottom: 760, left: 0, right: 220, height: 40 };
const recentListEl = makeEl('div');
recentListEl.id = 'recentList';
recentListEl._rect = { top: 700, bottom: 900, left: 0, right: 220, height: 200 };
recentListEl.querySelectorAll = (sel) => (sel === '.side-row[data-id]' ? [sideRow] : []);
closestMap(sideRow, { '#recentList .side-row[data-id], #favList .side-row[data-id]': sideRow });

/* ---------------- 假 store / api ---------------- */
const nodes = new Map([[1, { id: 1, name: '工作' }], [2, { id: 2, name: '生活' }]]);
const state = { selectedId: null, currentId: null, activeTags: [], sideView: null };
const store = {
  get: () => state,
  nodeOf: (id) => nodes.get(Number(id)) || null,
};

/* ---------------- 组装 window / document ---------------- */
const doc = bus({ body: makeEl('body'), documentElement: makeEl('html') });
doc.getElementById = (id) => {
  if (id === 'tree') return treeEl;
  if (id === 'crumbs') return crumbsEl;
  if (id === 'sideAttach') return panelEl;
  if (id === 'recentList') return recentListEl;
  return null;
};
// 坐标兜底要按选择器找正文整块（target 判不出时的同口径判定）
doc.querySelector = (sel) => (sel === 'main.content' ? contentEl : null);
// 树里的附件组：真机上用 querySelectorAll 逐个比矩形，这里只放一个组
treeEl.querySelectorAll = (sel) => (sel === '.att-group' ? [groupEl] : []);

const win = bus({ Garden: {}, document: doc, setTimeout, clearTimeout, console });

const uploads = [];
const toasts = [];
let refreshCalls = 0;
let reloadCalls = 0;
let previewCalls = 0;
let uploadHook = null;

const G = win.Garden;
G.store = store;
G.api = {
  api: {
    attachmentsUpload: (nodeId, file) => {
      const call = { nodeId, name: file.name };
      uploads.push(call);
      if (uploadHook) return uploadHook(call);
      return Promise.resolve({ id: `att_${uploads.length}`, name: file.name });
    },
  },
};
G.ui = {
  el: (tag, cls, text) => {
    const node = makeEl(tag);
    node.className = cls || '';
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  },
  toast: (msg) => { toasts.push(msg); },
};
G.appdata = { refreshAttachmentCounts: () => { refreshCalls += 1; return Promise.resolve(); } };
G.attachview = { reload: () => { reloadCalls += 1; } };
G.editView = { renderPreview: () => { previewCalls += 1; } };
G.treedrop = {
  rowAtY: (tree, y) => rows.find((r) => y >= r._rect.top && y < r._rect.bottom) || null,
};

function load(src) {
  return new Function('window', 'document', 'setTimeout', 'clearTimeout', src);
}
load(JS('components/draghit.js'))(win, doc, win.setTimeout, win.clearTimeout);
load(JS('components/dropfiles.js'))(win, doc, win.setTimeout, win.clearTimeout);
load(JS('components/attachdrop.js'))(win, doc, win.setTimeout, win.clearTimeout);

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

/* ---------------- 合成拖拽事件 ---------------- */
function file(name) {
  return { file: { name, size: 10 } };
}
function dir(name) {
  return { file: { name, size: 0 }, isDir: true };
}

function transfer(files, opts) {
  const opts2 = opts || {};
  const items = files.map((f) => ({
    kind: 'file',
    webkitGetAsEntry: () => ({ isDirectory: !!f.isDir }),
    // 真实环境里目录项拿不到 File，只有文件项能拿到
    getAsFile: () => (f.isDir ? null : f.file),
  }));
  return {
    types: opts2.types || ['Files'],
    // noFiles 模拟「外壳只填 items、files 是空的」这类拖放源
    files: opts2.noFiles ? [] : files.map((f) => f.file),
    items: opts2.noItems ? [] : items,
    dropEffect: opts2.dropEffect || '',
  };
}

function dragEvent(type, x, y, dataTransfer, screen, target) {
  const event = {
    type,
    clientX: x,
    clientY: y,
    dataTransfer,
    defaultPrevented: false,
    propagationStopped: false,
    preventDefault() { event.defaultPrevented = true; },
    stopPropagation() { event.propagationStopped = true; },
  };
  if (screen) { event.screenX = screen.x; event.screenY = screen.y; }
  if (target) event.target = target;
  return event;
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

/* 页面里不该再出现跟随指针的浮层。判定只有一个落点，视觉也只留落点行高亮；
   再加浮层就会出现两个位置不同的锚点，看起来像有两个触发区。恒为 null 才算对。 */
function hintBox() {
  return doc.body.children.find((c) => hasCls(c, 'file-hint')) || null;
}

function reset() {
  uploads.length = 0;
  toasts.length = 0;
  refreshCalls = 0;
  reloadCalls = 0;
  previewCalls = 0;
  uploadHook = null;
  state.selectedId = null;
  state.currentId = null;
  state.activeTags = [];
  panelEl.hidden = true;
  win.dispatch('dragend', {});        // 让被测代码自己收掉高亮与全局态
  doc.body.classList = klass();
  doc.body.children = [];
  rows.forEach((r) => { r.classList = klass(); });
  homeCrumb.classList = klass();
  workCrumb.classList = klass();
  treeEl.classList = klass();
  contentEl.classList = klass();
  groupEl.classList = klass();
}

/* ================= A. 落点判定 ================= */
function hitCases() {
  console.log('落点：树 / 面包屑 / 附件面板');
  reset();
  eq(G.draghit.hitAt(100, 15), { id: 1, name: '工作', el: rows[0], kind: 'row' }, '树行「工作」');
  eq(G.draghit.hitAt(100, 45), { id: 2, name: '生活', el: rows[1], kind: 'row' }, '树行「生活」');
  eq(G.draghit.hitAt(100, 200), null, '树外空白');
  eq(G.draghit.hitAt(100, -20), { id: 1, name: '工作', el: workCrumb, kind: 'crumb' }, '面包屑');
  eq(G.draghit.hitAt(10, -20), null, '面包屑「家」没有 id → 不能当落点');

  panelEl.hidden = false;
  eq(G.draghit.hitAt(100, 500), null, '面板可见但没有选中节点 → 不开');
  state.selectedId = 2;
  eq(G.draghit.hitAt(100, 500),
    { id: 2, name: '生活', el: panelEl, kind: 'panel' }, '面板可见 + 有选中节点');
  panelEl.hidden = true;
  eq(G.draghit.hitAt(100, 500), null, '面板隐藏 → 不开');
}

/* ================= A2. 用 event.target 认光标 ================= */
/* 壳把 clientX/clientY 填歪时（外部拖放填的是拖放图像左上角），坐标算出来的点
   会和真实光标差一大截。event.target 是引擎自己 hit-test 的结果，不经过这道
   转手，所以它是第一判据——这组用例专门盯「target 说话时坐标必须闭嘴」。 */
function targetCases() {
  console.log('识别：以光标压着的元素为准');

  /* --- target 在「工作」行，clientX 却落在「生活」行 --- */
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 45, transfer([file('t1.txt')]), null, rows[0]));
  eq(rows[0].classList.contains('file-into'), true, 'target 在「工作」→ 亮「工作」');
  eq(rows[1].classList.contains('file-into'), false, 'clientY=45 落在「生活」也不采信');
  eq(G.attachdrop.pointOf(dragEvent('dragenter', 100, 45, transfer([file('x.txt')]), null, rows[0])).hit.kind,
    'row', '命中来自 target，不是坐标');

  /* --- target 是行里的文字元素 → 上溯到行 --- */
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 0, 0, transfer([file('t2.txt')]), null, workText));
  eq(rows[0].classList.contains('file-into'), true, 'target 是行内文字也能归到该行');

  /* --- target 是树容器本身（树的空白）→ 归当前所在的这一层 --- */
  reset();
  state.currentId = 2;
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('t3.txt')]), null, treeEl));
  eq(rows[0].classList.contains('file-into'), false, '树空白：不点亮某一行（归的是这一层）');
  eq(rows[1].classList.contains('file-into'), false, '树空白：另一行也不点亮');
  eq(treeEl.classList.contains('file-into'), true, '树空白 → 整块树标成落点');
  eq(G.draghit.fromTarget({ target: treeEl }).kind, 'layer', 'kind 标明是「这一层」');
  eq(G.draghit.fromTarget({ target: treeEl }).id, 2, '归给当前所在的这一层');

  /* --- 根目录：currentId 为 null，附件必须挂在节点上 --- */
  reset();
  eq(G.draghit.fromTarget({ target: treeEl }), null, '根目录：树空白放不了');
  eq(G.draghit.noDropTip(), '根目录挂不了附件，先进入一个节点', '根目录的提示要说清原因');

  /* --- 标签筛选：树里是跨层结果，没有「这一层」可言 --- */
  reset();
  state.currentId = 2;
  state.activeTags = ['生活/照片'];
  eq(G.draghit.fromTarget({ target: treeEl }), null, '标签筛选态 → 树空白不算落点');

  /* --- 附件组：组上的 data-node 是权威，不用 currentId 去猜 --- */
  reset();
  state.currentId = 1;
  eq(G.draghit.fromTarget({ target: groupHead }),
    { id: 2, name: '生活', el: groupEl, kind: 'group' }, '组头 → 归组的节点');
  eq(G.draghit.fromTarget({ target: attRowEl }),
    { id: 2, name: '生活', el: groupEl, kind: 'group' }, '某一条附件 → 同样归这一层');
  eq(G.draghit.fromTarget({ target: groupEl }),
    { id: 2, name: '生活', el: groupEl, kind: 'group' }, '组内的空白缝 → 同样归这一层');

  /* --- 空文件夹的占位卡片 --- */
  reset();
  state.currentId = 1;
  eq(G.draghit.fromTarget({ target: emptyCard }).id, 1, '「此文件夹为空」→ 归当前层');

  /* --- target 是正文元素 → 归正在读的这篇 --- */
  reset();
  state.selectedId = 1;
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('t4.txt')]), null, contentEl));
  eq(rows[0].classList.contains('file-into'), false, '指针在正文：不点亮树里的行');
  eq(contentEl.classList.contains('file-into'), true, '正文整块标成落点');
  eq(G.draghit.fromTarget({ target: contentEl }).id, 1, '归给正文当前这篇');

  /* --- target 是 body：这一层没有精度，退回坐标（逃生阀）--- */
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('t5.txt')]), null, doc.body));
  eq(rows[0].classList.contains('file-into'), true, 'target 只有 body 时按坐标兜底');

  /* --- 面包屑 --- */
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('t6.txt')]), null, workCrumb));
  eq(workCrumb.classList.contains('file-into'), true, 'target 是面包屑 → 亮面包屑');
  eq(rows[0].classList.contains('file-into'), false, '不再顺手点亮树行');

  /* --- 家图标没有 id → 落空 --- */
  reset();
  eq(G.draghit.fromTarget({ target: homeCrumb }), null, '家图标 → 明确落空（不是「判不出来」）');

  /* --- 附件面板：有选中才有落点 --- */
  reset();
  panelEl.hidden = false;
  eq(G.draghit.fromTarget({ target: panelEl }), null, '面板可见但没选中 → 落空');
  state.selectedId = 2;
  eq(G.draghit.fromTarget({ target: panelEl }),
    { id: 2, name: '生活', el: panelEl, kind: 'panel' }, '面板 + 选中 → 归到选中节点');

  /* --- 附件总览是「列表」，归谁要看这块列表在看谁，不是看选中项 ---
     列表可能是全库（getViewNodeId 为 null），那时根本没有归属可言；
     选中项还停在上一个节点，按它归属就等于把文件塞进用户没在看的节点。 */
  reset();
  panelEl.hidden = false;
  state.selectedId = 1;
  G.attachpanel = { getViewNodeId: () => 2 };
  const scoped = G.draghit.fromTarget({ target: panelEl });
  eq(scoped && scoped.id, 2, '附件视图按列表作用域归属，不按选中项');

  G.attachpanel = { getViewNodeId: () => null };
  state.selectedId = 1;
  eq(G.draghit.fromTarget({ target: panelEl }), null,
    '全库附件视图 → 落空（选中项不能冒充归属）');

  G.attachpanel = undefined;
  const fallback = G.draghit.fromTarget({ target: panelEl });
  eq(fallback && fallback.id, 1, '拿不到视图作用域时退回选中项');
  panelEl.hidden = true;
  state.selectedId = null;

  /* --- 三态：落点 / 确定落空 / 判不出来，不能混成一个 null --- */
  reset();
  eq(G.draghit.fromTarget({ target: contentEl }), null,
    '欢迎页（没选中任何节点）时正文 → null（确定没有落点）');
  eq(G.draghit.fromTarget({ target: doc.body }), undefined, 'body → undefined（这一层判不出来）');
  eq(G.draghit.fromTarget({}), undefined, '事件里没有 target → 交给坐标');
  eq(G.draghit.fromTarget({ target: { nodeType: 3 } }), undefined, '文本节点 → 交给坐标');
  eq(G.draghit.fromTarget(null), undefined, '空事件不抛错');

  /* --- 坐标兜底与 target 口径必须一致 ---
     同一个位置，问 target 归本层、算坐标却落空，就等于存在两套判定；这正是
     当初「两个触发点」的成因。target 判不出（body）时才走坐标，那时也得一样准。 */
  reset();
  state.currentId = 1;
  state.selectedId = 2;
  treeEl._rect = { top: 0, bottom: 400, left: 0, right: 220, height: 400 };
  contentEl._rect = { top: 0, bottom: 800, left: 300, right: 900, height: 800 };
  // y=300 在树内、行与附件组以下 → 只剩「这一层的地面」这一种解释
  const blankHit = G.draghit.hitAt(100, 300);
  eq(blankHit && blankHit.id, 1, '坐标兜底：树空白归当前层');
  eq(blankHit && blankHit.kind, 'layer', '坐标兜底：树空白算「层」不是「行」');
  const bodyHit = G.draghit.hitAt(500, 300);
  eq(bodyHit && bodyHit.id, 2, '坐标兜底：正文归当前笔记');
  treeEl._rect = { top: 0, bottom: 60, left: 0, right: 220, height: 60 };
  contentEl._rect = { top: 0, bottom: 30, left: 0, right: 200, height: 30 };
  state.currentId = null;
  state.selectedId = null;

  /* --- 最近访问 / 收藏列表里的行：跨层列表，行本身带归属 --- */
  reset();
  const sideHit = G.draghit.fromTarget({ target: sideRow });
  eq(sideHit && sideHit.id, 2, '最近访问的行 → 归该行笔记');
  eq(sideHit && sideHit.kind, 'side', '是「列表行」不是「树行」');
  const sideCoord = G.draghit.hitAt(100, 740);
  eq(sideCoord && sideCoord.id, 2, '坐标兜底也认列表行');

  /* --- 落空提示要分场景：全库附件视图里让人「拖到附件区」等于没说 --- */
  reset();
  state.sideView = 'attachments';
  state.currentId = 1;
  G.attachpanel = { getViewNodeId: () => null };
  eq(G.draghit.noDropTip(), '这里是全库附件视图，先打开一篇笔记或进入一个层级再拖',
    '全库附件视图不能说「拖到附件区」');
  G.attachpanel = undefined;
  state.sideView = null;
  state.currentId = null;
  eq(G.draghit.noDropTip(), '根目录挂不了附件，先进入一个节点', '根目录的提示');

  /* --- target 给出答案时不许再量坐标 ---
     dragover 每秒几十次，每条都走 getBoundingClientRect 就是每秒几十次强制重排，
     拖着文件在窗口里移动会发涩。这条锁的是「target 优先」这个性能契约。 */
  reset();
  const fastEv = dragEvent('dragenter', 100, 45, transfer([file('p.txt')]), null, rows[0]);
  const viaTarget = G.attachdrop.pointOf(fastEv);
  eq(viaTarget.src, 'target', 'target 有答案时不走坐标分支（不量矩形）');
  eq(viaTarget.hit && viaTarget.hit.kind, 'row', '仍然按 target 判定落点');

  /* --- 松手按 target 走，不看坐标 --- */
  reset();
  doc.dispatch('drop', dragEvent('drop', 100, 45, transfer([file('落这里.txt')]), null, rows[0]));
  return flush().then(() => {
    eq(uploads[0] && uploads[0].nodeId, 1, '松手按 target 导入到「工作」');
    eq(uploads[0] && uploads[0].name, '落这里.txt', '带的是真文件名');
    eq(rows[0].classList.contains('file-into'), false, '导入后高亮清掉');
  });
}

/* ================= B. 拖拽视觉 ================= */
function dragVisual() {
  console.log('拖拽：进入 / 移动 / 离开');
  reset();
  const dt = transfer([file('a.txt')]);
  const enter = dragEvent('dragenter', 100, 15, dt);
  doc.dispatch('dragenter', enter);
  eq(enter.defaultPrevented, true, '带 Files → 拦下默认行为（不让 Edge 导航）');
  eq(doc.body.classList.contains('file-dragging'), true, '进入拖拽态');
  eq(rows[0].classList.contains('file-into'), true, '目标行高亮');
  eq(hintBox(), null, '没有跟随指针的浮层（判定与视觉都只有落点行这一处）');

  const over = dragEvent('dragover', 100, 45, dt);
  doc.dispatch('dragover', over);
  eq(over.defaultPrevented, true, 'dragover 也要拦');
  eq(dt.dropEffect, 'copy', '可落点 → copy');
  eq(rows[0].classList.contains('file-into'), false, '旧目标取消高亮');
  eq(rows[1].classList.contains('file-into'), true, '新目标高亮');

  doc.dispatch('dragenter', dragEvent('dragenter', 100, 45, dt));  // 行间移动：enter 先到
  doc.dispatch('dragleave', dragEvent('dragleave', 100, 15, dt)); // 旧行 leave 后抵消
  eq(doc.body.classList.contains('file-dragging'), true, '行间移动 → 仍在拖拽态');
  eq(rows[1].classList.contains('file-into'), true, '新目标保持高亮');
  doc.dispatch('dragleave', dragEvent('dragleave', 100, 45, dt));
  eq(doc.body.classList.contains('file-dragging'), false, '指针离开窗口 → 收摊');
  eq(rows[1].classList.contains('file-into'), false, '离开窗口后取消高亮');
  eq(hintBox(), null, '离开窗口后也不留浮层');

  const plain = dragEvent('dragenter', 100, 15, transfer([], { types: ['text/plain'] }));
  doc.dispatch('dragenter', plain);
  eq(plain.defaultPrevented, false, '不带 Files 的拖拽（内部拖拽/文字）不插手');

  /* --- 树被重画：同一个节点换成了新元素，高亮要跟到新元素上 ---
     按 id 短路会认为「它已经亮着了」，新元素上其实什么都没有，高亮凭空消失。 */
  console.log('拖拽：树重画后高亮跟到新元素');
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('r.txt')]), null, rows[0]));
  eq(rows[0].classList.contains('file-into'), true, '重画前：旧元素亮着');
  const fresh = row(1, '工作', 0);
  closestMap(fresh, { '#tree .node[data-id]': fresh, '#tree': treeEl });
  doc.dispatch('dragover', dragEvent('dragover', 100, 15, transfer([file('r.txt')]), null, fresh));
  eq(fresh.classList.contains('file-into'), true, '重画后：换成新元素也要点亮');
  eq(rows[0].classList.contains('file-into'), false, '旧元素的高亮清掉');
  reset();
}

/* ================= C. 松手导入 ================= */
async function dropCases() {
  console.log('松手：单个文件');
  reset();
  const dt = transfer([file('a.txt')]);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, dt));
  const drop = dragEvent('drop', 100, 15, dt);
  doc.dispatch('drop', drop);
  eq(drop.defaultPrevented, true, 'drop 拦下默认行为');
  eq(drop.propagationStopped, true, 'drop 不再冒泡');
  await flush();
  eq(uploads, [{ nodeId: 1, name: 'a.txt' }], '传给 api 的是节点 id + 文件');
  eq(refreshCalls, 1, '导入成功后刷新附件徽标');
  eq(reloadCalls, 1, '刷新附件视图');
  eq(previewCalls, 1, '刷新正文附件区');
  eq(toasts[toasts.length - 1], '已导入「a.txt」', '成功提示带文件名');
  eq(doc.body.classList.contains('file-dragging'), false, '结束后退出拖拽态');
  eq(rows[0].classList.contains('file-into'), false, '结束后目标取消高亮');
  eq(hintBox(), null, '结束后不留浮层');

  console.log('松手：本层 / 正文 / 附件组');
  reset();
  state.currentId = 1;
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer([file('本层.log')]), null, treeEl));
  await flush();
  eq(uploads, [{ nodeId: 1, name: '本层.log' }], '松手在树空白 → 导入到当前层');
  eq(toasts[toasts.length - 1], '已导入「本层.log」', '落进本层也要有回执');

  reset();
  state.selectedId = 2;
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer([file('这篇.baj')]), null, contentEl));
  await flush();
  eq(uploads, [{ nodeId: 2, name: '这篇.baj' }], '松手在正文 → 导入到正在读的这篇');

  reset();
  state.currentId = 1;
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer([file('组里.txt')]), null, groupHead));
  await flush();
  eq(uploads, [{ nodeId: 2, name: '组里.txt' }], '松手在附件组 → 导入到组上那个节点');

  reset();
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer([file('根上.txt')]), null, treeEl));
  await flush();
  eq(uploads.length, 0, '根目录不接收');
  eq(toasts[toasts.length - 1], '根目录挂不了附件，先进入一个节点', '根层松手要说清原因');

  console.log('松手：多文件按顺序传');
  reset();
  let release = null;
  uploadHook = (call) => {
    if (call.name === 'a.txt') {
      return new Promise((resolve) => { release = () => resolve({ id: 'x' }); });
    }
    return Promise.resolve({ id: 'y' });
  };
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15,
    transfer([file('a.txt'), file('b.txt')])));
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer([file('a.txt'), file('b.txt')])));
  await flush();
  eq(uploads, [{ nodeId: 1, name: 'a.txt' }], '第一个没落地前不发第二个');
  release();
  await flush();
  eq(uploads, [
    { nodeId: 1, name: 'a.txt' }, { nodeId: 1, name: 'b.txt' },
  ], '前一个完成后再传下一个');
  eq(toasts[toasts.length - 1], '已导入 2 个文件到「工作」', '多文件汇总提示');

  console.log('松手：文件夹 / 非法落点 / 空');
  reset();
  const mixed = [file('a.txt'), Object.assign(dir('相册'), { isDir: true })];
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer(mixed)));
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer(mixed)));
  await flush();
  eq(uploads, [{ nodeId: 1, name: 'a.txt' }], '文件夹跳过，文件照传');
  eq(toasts[toasts.length - 1], '已导入 1 个文件到「工作」（文件夹已跳过）',
    '跳过的文件夹并在结果里说，不单开一条盖掉进度');

  reset();
  const onlyDirs = [Object.assign(dir('相册'), { isDir: true })];
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer(onlyDirs)));
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer(onlyDirs)));
  await flush();
  eq(uploads.length, 0, '只有文件夹 → 一个都不传');
  eq(toasts, ['暂不支持拖入文件夹'], '只有文件夹的提示');

  reset();
  state.currentId = 1;               // 有当前层，但落点在树外的空白
  const outside = transfer([file('a.txt')]);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 200, outside));
  doc.dispatch('drop', dragEvent('drop', 100, 200, outside));
  await flush();
  eq(uploads.length, 0, '落在空白处 → 不传');
  eq(toasts, ['拖到节点行、附件区或正文上再松手'], '空白处松手的提示');

  reset();
  const empty = dragEvent('drop', 100, 15, transfer([], { types: ['text/plain'], noItems: true }));
  doc.dispatch('drop', empty);
  await flush();
  eq(empty.defaultPrevented, false, 'DataTransfer 里没有 Files → 不拦');
  eq(uploads.length, 0, '没有文件 → 不发请求');

  console.log('松手：壳只说有 Files，却一个都不给');
  reset();
  const ghost = { types: ['Files'], files: [], items: [], dropEffect: '' };
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, ghost));
  doc.dispatch('drop', dragEvent('drop', 100, 15, ghost));
  await flush();
  eq(uploads.length, 0, '没有 File 对象 → 一个都不传');
  eq(toasts[toasts.length - 1], '没有读到文件（files=0 items=0(无) types=Files）',
     '读不到文件时把原始形状报出来，别只说「没读到」');

  console.log('松手：外壳只填 items（files 为空）');
  reset();
  const shellOnly = transfer([file('只有项.log')], { noFiles: true });
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, shellOnly));
  doc.dispatch('drop', dragEvent('drop', 100, 15, shellOnly));
  await flush();
  eq(uploads, [{ nodeId: 1, name: '只有项.log' }], 'files 空时从 items 取到文件');
  eq(toasts[toasts.length - 1], '已导入「只有项.log」', '只填 items 也能正常收尾');

  reset();
  const twoItems = [file('a.log'), file('b.baj')];
  const onlyItems = transfer(twoItems, { noFiles: true });
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, onlyItems));
  doc.dispatch('drop', dragEvent('drop', 100, 15, onlyItems));
  await flush();
  eq(uploads.length, 2, '只填 items 时多个文件都要收全');
  eq(uploads.map((u) => u.name), ['a.log', 'b.baj'], '文件名与顺序都不丢');

  reset();
  const brokenEntry = transfer([file('坏入口.baj')]);
  brokenEntry.items[0].webkitGetAsEntry = () => { throw new Error('不支持'); };
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, brokenEntry));
  doc.dispatch('drop', dragEvent('drop', 100, 15, brokenEntry));
  await flush();
  eq(uploads, [{ nodeId: 1, name: '坏入口.baj' }], 'entry 接口抛异常不阻塞导入');

  console.log('松手：失败汇总');
  reset();
  uploadHook = () => Promise.reject(new Error('磁盘满了'));
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('a.txt')])));
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer([file('a.txt')])));
  await flush();
  eq(refreshCalls, 0, '全失败 → 不刷徽标');
  eq(toasts[toasts.length - 1], '磁盘满了', '失败提示用后端原因');

  reset();
  uploadHook = () => Promise.resolve(null);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('无回应.log')])));
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer([file('无回应.log')])));
  await flush();
  eq(toasts[toasts.length - 1], '上传通道没有回应，检查后端是否在运行',
     '拿不到响应时不能只说「没导入成功」');

  /* 部分成功：只说「1 个没成功」，用户不知道另外 2 个进来了没有——正是当初
     「拖进去没显示」最难自己判断的地方，两个数都得说。 */
  console.log('松手：部分成功要说清成功几个');
  reset();
  let nth = 0;
  uploadHook = () => {
    nth += 1;
    return nth === 1 ? Promise.resolve({ id: 'ok1' }) : Promise.reject(new Error('磁盘满了'));
  };
  const two = transfer([file('好.txt'), file('坏.txt')]);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, two));
  doc.dispatch('drop', dragEvent('drop', 100, 15, two));
  await flush();
  eq(toasts[toasts.length - 1], '已导入 1 个，1 个失败：磁盘满了', '部分成功：成功数和原因都要说');

  /* 文件 + 文件夹混着拖：跳过的提示不能单开一条把「正在导入」盖掉，
     否则用户先看到「文件夹已跳过」，以为文件也没进去。 */
  console.log('松手：文件夹着文件夹');
  reset();
  const mixedDrop = transfer([file('a.txt'), dir('相册')]);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, mixedDrop));
  doc.dispatch('drop', dragEvent('drop', 100, 15, mixedDrop));
  await flush();
  eq(toasts[toasts.length - 1], '已导入 1 个文件到「工作」（文件夹已跳过）',
     '跳过的文件夹并在结果里说，不单开一条');
}

/* ================= D. 上传 URL：文件名的边界（真跑 api.js） ================= */
function loadApi(src) {
  // fetch 得走形参：Node 24 自带全局 fetch，不注入就会真的发请求。
  return new Function('window', 'document', 'setTimeout', 'clearTimeout', 'fetch', src);
}

function decodeQuery(url, key) {
  const pair = (url.split('?')[1] || '').split('&').find((kv) => kv.startsWith(`${key}=`));
  if (pair === undefined) return null;
  // 与后端 parse_qs 同口径：先把 + 当空格，再 percent 解码
  return decodeURIComponent(pair.slice(key.length + 1).replace(/\+/g, ' '));
}

function uploadUrlCases() {
  console.log('上传 URL：文件名必须编码后才能进查询串');
  const calls = [];
  let reply = { ok: true, data: { id: 'att_1' } };
  const apiWin = bus({
    Garden: {},
    console,
    setTimeout,
    clearTimeout,
    fetch: (url, init) => {
      calls.push({ url, init });
      return Promise.resolve({ json: () => Promise.resolve(reply) });
    },
  });
  apiWin.Garden.ui = { toast: () => {} };
  apiWin.Garden.bridge = { call: () => Promise.resolve(null), isReady: () => true };
  loadApi(JS('api.js'))(apiWin, doc, setTimeout, clearTimeout, apiWin.fetch);
  const up = apiWin.Garden.api.api.attachmentsUpload;
  const nasty = "报价 & 结算 #12 (30%+) 'a.txt";
  const wait = (fn) => fn().then((v) => ({ ok: true, v }), (e) => ({ ok: false, msg: e.message }));

  return (async () => {
    const out = [];
    out.push(await wait(() => up(7, { name: nasty })));
    const query = calls[0].url.split('?')[1];
    eq(decodeQuery(calls[0].url, 'name'), nasty, '特殊字符文件名原样回来（& # % + 空格 引号）');
    eq(decodeQuery(calls[0].url, 'node_id'), '7', '节点 id 也在查询串里');
    eq(query.split('&').length, 2, '名字里的 & 没被当成参数分隔符');
    eq([calls[0].init.method, calls[0].init.headers['Content-Type']],
      ['POST', 'application/octet-stream'], '裸字节 POST，不是 JSON');
    eq(calls[0].init.body.name, nasty, 'body 就是那个 File');

    out.push(await wait(() => up(7, {})));
    eq(decodeQuery(calls[1].url, 'name'), '', '没有文件名也发得出（后端拿临时名兜底）');

    reply = { ok: false, error: { code: 'BAD_REQUEST', message: '上传内容为空' } };
    const refused = await wait(() => up(7, { name: '空.txt' }));
    eq([refused.ok, refused.msg], [false, '上传内容为空'], '后端拒绝时把原因原样抛给调用方');
    return out;
  })();
}

/* ================= E. 连续拖入 / 同名 / 空文件 ================= */
async function concurrencyCases() {
  console.log('边界：两次拖入撞在一起');
  reset();
  let release1 = null;
  uploadHook = (call) => new Promise((resolve) => {
    if (call.nodeId === 1) { release1 = resolve; } else { resolve({ id: 'z' }); }
  });
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('a.txt')])));
  doc.dispatch('drop', dragEvent('drop', 100, 15, transfer([file('a.txt')])));
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 45, transfer([file('b.txt')])));
  doc.dispatch('drop', dragEvent('drop', 100, 45, transfer([file('b.txt')])));
  await flush();
  eq(uploads, [{ nodeId: 1, name: 'a.txt' }, { nodeId: 2, name: 'b.txt' }],
    '第一次还挂在空中时，第二次照样发得出');
  eq(G.attachdrop.isDragging(), false, '两次松手后都收了拖拽态');
  if (release1) release1({ id: 'y' });
  await flush();
  eq(refreshCalls, 2, '两条导入各刷一次徽标');

  console.log('边界：同名文件连着拖入');
  reset();
  const twins = transfer([file('同名.png'), file('同名.png')]);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, twins));
  doc.dispatch('drop', dragEvent('drop', 100, 15, twins));
  await flush();
  eq(uploads.length, 2, '两个同名文件各传一次（撞名由后端加 (2)）');

  /* 0 字节是合法文件（新建的空文件、被清空过的日志）。前端不预判大小，
     传输层也不能把「Content-Length: 0」当成「这个请求没带长度」。 */
  console.log('边界：空文件照传');
  reset();
  const one = transfer([{ file: { name: '空.txt', size: 0 } }]);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, one));
  doc.dispatch('drop', dragEvent('drop', 100, 15, one));
  await flush();
  eq(uploads, [{ nodeId: 1, name: '空.txt' }], '前端不预判大小，照传');
  eq(refreshCalls, 1, '空文件导入成功也要刷徽标');
  eq(toasts[toasts.length - 1], '已导入「空.txt」', '空文件按普通文件对待');
}

/* ================= C. 坐标来源互校 ================= */
/* 拖放坐标不一定还是浏览器习惯的那套：壳会把 OLE 的物理像素直接当 CSS 下发，
   150% 缩放下整体放大 1.5 倍。这里不预设宿主属于哪种，验证的是「两个来源当场互校」：
   越界检查 → 差值判断 → 命中证据兜底。 */
function shellEnv(dpr, wx, wy) {
  win.devicePixelRatio = dpr;
  win.screenX = wx;
  win.screenY = wy;
  win.innerWidth = 1280;
  win.innerHeight = 820;
}

async function coordCases() {
  console.log('坐标：两个来源当场互校，不信宿主自报');

  /* --- 普通浏览器：两来源对得上，照用 clientX --- */
  shellEnv(1, 80, 40);
  reset();
  const plain = transfer([file('浏览器.txt')]);
  const plainEv = dragEvent('dragenter', 100, 15, plain, { x: 180, y: 55 });
  doc.dispatch('dragenter', plainEv);
  eq(rows[0].classList.contains('file-into'), true, 'dpr=1 两来源一致 → 用 clientX 命中「工作」');
  eq(G.attachdrop.pointOf(plainEv).x, 100, '落点就是 clientX 的 100');

  /* --- 壳里：物理像素当 CSS 用 --- */
  shellEnv(1.5, 80, 40);
  reset();
  const shell = transfer([file('壳里.txt')]);
  // 真实光标 CSS (100,15) → 物理 (270,82.5)；壳原样下发 clientX/Y=(190,42.5)
  const shellEv = dragEvent('dragenter', 190, 42.5, shell, { x: 270, y: 82.5 });
  doc.dispatch('dragenter', shellEv);
  eq(rows[0].classList.contains('file-into'), true, '壳里：screenX 折回后命中「工作」');
  eq(rows[1].classList.contains('file-into'), false, '没被放大过的 clientX 带到下一行');
  eq(G.attachdrop.pointOf(shellEv).x, 100, '落点折回 CSS x=100');
  eq(G.attachdrop.pointOf(shellEv).y, 15, '纵向也折回 CSS y=15');

  /* --- 松手走同一套解析，不会跟高亮错位 --- */
  doc.dispatch('drop', dragEvent('drop', 190, 42.5, shell, { x: 270, y: 82.5 }));
  await flush();
  eq(uploads[0] && uploads[0].nodeId, 1, 'drop 与高亮同一套算法 → 导入到「工作」');

  /* --- 折算点跑出视口：这条公式不成立，退回浏览器给的值 --- */
  shellEnv(1.5, 400, 40);
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 20, 15, transfer([file('越界.txt')]),
    { x: 3000, y: 82.5 }));
  eq(rows[0].classList.contains('file-into'), true, '折算点越界 → 退回 clientX，仍能命中');

  /* --- 两个来源对不上时只信 screen：绝不因为「折算落空」回头用 client --- */
  shellEnv(1.5, 80, 40);
  reset();
  // 真实光标在 (250,200) 的空白；clientX/clientY 在 (100,15) 的「工作」行上。
  // 旧逻辑会「首选落空就换源」，于是同一时刻冒出一个假高亮——这就是两个触发点。
  const swapEv = dragEvent('dragenter', 100, 15, transfer([file('换源.txt')]),
    { x: 495, y: 360 });
  doc.dispatch('dragenter', swapEv);
  eq(G.attachdrop.pointOf(swapEv).src, 'screen', '两个来源对不上时只信 screen');
  eq(G.attachdrop.pointOf(swapEv).hit, null, '折算落空就是落空，不拿 client 硬凑一个落点');
  eq(rows[0].classList.contains('file-into'), false, '空白处不会高亮上面那一行');
  eq(doc.body.classList.contains('file-no-drop'), true, '如实标成不能放');

  /* --- 视口内没有可放置区：仍然允许放下 --- */
  reset();
  state.currentId = 1;
  const empty = transfer([file('空白.txt')]);
  const blank = dragEvent('dragover', 100, 300, empty);
  doc.dispatch('dragover', blank);
  eq(blank.dataTransfer.dropEffect, 'copy', '无落点也置 copy —— 置 none 会让 OLE 松手连 drop 都不发');
  eq(doc.body.classList.contains('file-no-drop'), true, '仍然标明这里不能放');
  eq(G.attachdrop.pointOf(blank).hit, null, '空白处确实没有落点');

  /* --- 落在空白处松手：收下、提示、不发请求 --- */
  doc.dispatch('drop', dragEvent('drop', 100, 300, empty));
  await flush();
  eq(toasts[toasts.length - 1], '拖到节点行、附件区或正文上再松手', '松手在空白 → 明说能找到落点的地方');
  eq(uploads.length, 0, '没落点就不发上传请求');

  /* --- 事件里没有 screenX：只信 clientX --- */
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 45, transfer([file('无屏幕坐标.txt')])));
  eq(rows[1].classList.contains('file-into'), true, '没有 screenX 就只信 clientX');

  /* --- 窗口贴屏幕角、光标也在角上：gap 会缩进阈值，靠宿主自报顶住 --- */
  shellEnv(1.5, 0, 0);
  win.__dgDragUnit = 'physical';
  reset();
  // 真值 CSS (20,28) 在「工作」行；壳放大 1.5 倍下发 (30,42)，会落到「生活」
  doc.dispatch('dragenter', dragEvent('dragenter', 30, 42, transfer([file('贴边.txt')]),
    { x: 30, y: 42 }));
  eq(rows[0].classList.contains('file-into'), true, '贴身拖动时靠宿主自报顶住，仍命中「工作」');

  delete win.__dgDragUnit;
  shellEnv(1, 0, 0);
}

/* ================= D. 边界 ================= */
/* 按「壳的错误口径」反推一条事件：OLE 送物理像素，壳直接当 CSS 下发给 DOM。
   clientX 因此是 phys - 窗口原点（没除 dpr），screenX 才是真正的物理光标。 */
function shellEvent(type, cssX, cssY, dt, env) {
  const px = (cssX + env.wx) * env.dpr;
  const py = (cssY + env.wy) * env.dpr;
  return dragEvent(type, px - env.wx, py - env.wy, dt, { x: px, y: py });
}

async function edgeCases() {
  console.log('边界：缩放档位 / 负原点 / 容差 / 退化输入');

  /* --- 各缩放档位：同一个 CSS 落点，六档缩放都要回到同一行 --- */
  [[1, '100%'], [1.25, '125%'], [1.5, '150%'], [1.75, '175%'], [2, '200%'], [3, '300%']]
    .forEach(([dpr, label]) => {
      shellEnv(dpr, 80, 40);
      reset();
      const env = { dpr, wx: 80, wy: 40 };
      const ev = shellEvent('dragenter', 100, 15, transfer([file(`${label}.txt`)]), env);
      doc.dispatch('dragenter', ev);
      eq(rows[0].classList.contains('file-into'), true, `${label} 缩放下折回「工作」`);
      eq(G.attachdrop.pointOf(ev).x, 100, `${label} 缩放下落点都回到 CSS 的 100`);
    });

  /* --- 窗口在副屏：原点为负 --- */
  shellEnv(1.5, -1920, 40);
  reset();
  doc.dispatch('dragenter',
    shellEvent('dragenter', 100, 15, transfer([file('副屏.txt')]), { dpr: 1.5, wx: -1920, wy: 40 }));
  eq(rows[0].classList.contains('file-into'), true, '窗口原点为负时照样折回「工作」');
  eq(rows[1].classList.contains('file-into'), false, '没被负坐标带到下一行');

  /* --- 两来源几乎一致（差 2px），但 client 差一点点越过树右边界 ---
     不再「换源凑落点」：越界就是没落点，否则同一时刻会冒出第二个假高亮 */
  shellEnv(1, 0, 0);
  reset();
  const edgeEv = dragEvent('dragenter', 221, 15, transfer([file('贴右边.txt')]),
    { x: 219, y: 15 });
  doc.dispatch('dragenter', edgeEv);
  eq(G.attachdrop.pointOf(edgeEv).src, 'client', '差值 2px 算一致，用 client');
  eq(rows[0].classList.contains('file-into'), false, '越过树右边界就是落空，不拿 screen 去凑');
  eq(doc.body.classList.contains('file-no-drop'), true, '如实标成不能放');

  /* --- 差值恰在容差线上（16）：仍算一致，用 client，同样不换源 --- */
  reset();
  const tolEv = dragEvent('dragenter', 226, 15, transfer([file('容差线.txt')]),
    { x: 210, y: 15 });
  doc.dispatch('dragenter', tolEv);
  eq(G.attachdrop.pointOf(tolEv).src, 'client', '差值 16 未超容差');
  eq(rows[0].classList.contains('file-into'), false, '落空也照样不换源');

  /* --- dpr 读到 0：按 1 兜底，不能除零 --- */
  win.devicePixelRatio = 0;
  win.screenX = 0;
  win.screenY = 0;
  win.innerWidth = 1280;
  win.innerHeight = 820;
  reset();
  const dpr0Ev = dragEvent('dragenter', 100, 15, transfer([file('dpr0.txt')]),
    { x: 100, y: 15 });
  doc.dispatch('dragenter', dpr0Ev);
  eq(rows[0].classList.contains('file-into'), true, 'dpr 为 0 时按 1 兜底，不除零');
  eq(G.attachdrop.pointOf(dpr0Ev).x, 100, '兜底后落点也没被 NaN 污染');

  /* --- screen 坐标是 NaN：退回 client，不能中毒 --- */
  win.devicePixelRatio = 1.5;
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('nan.txt')]),
    { x: NaN, y: NaN }));
  eq(rows[0].classList.contains('file-into'), true, 'screen 是 NaN 时退回 client');

  /* --- 视口尺寸读不到：不夹紧坐标 --- */
  win.innerWidth = 0;
  win.innerHeight = 0;
  win.devicePixelRatio = 1;
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('无视口.txt')])));
  eq(rows[0].classList.contains('file-into'), true, 'innerWidth 为 0 时不夹紧，照常命中');

  /* --- 视口两个角 --- */
  shellEnv(1, 0, 0);
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 0, 0, transfer([file('左上角.txt')])));
  eq(rows[0].classList.contains('file-into'), true, '(0,0) 属于首行');

  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 1279, 819, transfer([file('右下角.txt')])));
  eq(doc.body.classList.contains('file-no-drop'), true, '视口右下角不在任何落点上');
  eq(rows[rows.length - 1].classList.contains('file-into'), false, '没有行被误高亮');

  /* --- 首选落面板、次选落行：停在面板，不为「更精确」而跳 --- */
  shellEnv(1.5, 80, 40);
  reset();
  panelEl.classList = klass();
  panelEl.hidden = false;
  state.selectedId = 2;
  // 折算点 (100,500) 落在附件面板；clientX/Y 那条在 (100,15) 的「工作」行
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('面板.txt')]),
    { x: 270, y: 810 }));
  eq(panelEl.classList.contains('file-into'), true, '首选落在面板就停在面板');
  eq(rows[0].classList.contains('file-into'), false, '不会为更精确的行而中途跳走');

  /* --- 悬停在 A 行、在 B 行松手：松手位置才算数 --- */
  shellEnv(1, 0, 0);
  reset();
  const moved = transfer([file('换行.txt')]);
  doc.dispatch('dragover', dragEvent('dragover', 100, 15, moved));
  eq(rows[0].classList.contains('file-into'), true, '悬停在第一行');
  doc.dispatch('drop', dragEvent('drop', 100, 45, moved));
  await flush();
  eq(uploads[0] && uploads[0].nodeId, 2, 'drop 自己重算坐标 → 导到第二行');

  /* --- 拖到一半按 Esc --- */
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('取消.txt')])));
  win.dispatch('dragend', {});
  eq(hintBox(), null, 'Esc 取消后不留浮层');
  eq(doc.body.classList.contains('file-dragging'), false, '拖拽态清掉');
  eq(G.attachdrop.isDragging(), false, '内部状态也收了');

  /* --- 拖出窗口再拖回来 --- */
  reset();
  const back = transfer([file('回来.txt')]);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, back));
  doc.dispatch('dragleave', dragEvent('dragleave', 0, 0, back));
  eq(G.attachdrop.isDragging(), false, '拖出窗口即收摊');
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 45, back));
  eq(G.attachdrop.isDragging(), true, '再拖进来重新开始');
  eq(rows[1].classList.contains('file-into'), true, '落点跟着更新到第二行');

  /* --- 没有 Files 的拖拽：一个字都不做 --- */
  reset();
  const textDrag = dragEvent('dragenter', 100, 15, transfer([], { types: ['text/plain'] }));
  doc.dispatch('dragenter', textDrag);
  eq(textDrag.defaultPrevented, false, '文字拖拽不拦默认行为');
  eq(doc.body.classList.contains('file-dragging'), false, '也不进拖拽态');

  /* --- 同一个事件算两次，结果必须一致（无隐藏状态） --- */
  shellEnv(1.5, 80, 40);
  const once = dragEvent('dragenter', 190, 42.5, transfer([file('幂等.txt')]), { x: 270, y: 82.5 });
  const first = G.attachdrop.pointOf(once);
  const again = G.attachdrop.pointOf(once);
  eq([first.x, first.y, first.src], [again.x, again.y, again.src], '同一事件两次解析完全一致');

  /* --- 窗口失焦：定时器被节流也得出得来 --- */
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('失焦.txt')])));
  eq(rows[0].classList.contains('file-into'), true, '失焦前高亮正常');
  win.dispatch('blur', {});
  eq(rows[0].classList.contains('file-into'), false, '窗口失焦 → 立刻收掉高亮');
  eq(G.attachdrop.isDragging(), false, '内部状态也收了');

  /* --- 拖放源被强杀：leave 和 dragend 都不来，只能靠心跳收摊 --- */
  reset();
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, transfer([file('强杀.txt')])));
  eq(rows[0].classList.contains('file-into'), true, '强杀前高亮正常');
  eq(G.attachdrop.isDragging(), true, '强杀前处在拖拽态');
  await new Promise((resolve) => setTimeout(resolve, 1400));
  eq(rows[0].classList.contains('file-into'), false, '心跳超时 → 高亮自己收掉，不会永久钉住');
  eq(G.attachdrop.isDragging(), false, '内部状态也收了');
  eq(doc.body.classList.contains('file-dragging'), false, '拖拽态清掉');

  /* --- 心跳不能误伤：持续有 dragover 就一直保持 --- */
  reset();
  const live = transfer([file('持续.txt')]);
  doc.dispatch('dragenter', dragEvent('dragenter', 100, 15, live));
  await new Promise((resolve) => setTimeout(resolve, 700));
  doc.dispatch('dragover', dragEvent('dragover', 100, 45, live));
  await new Promise((resolve) => setTimeout(resolve, 700));
  eq(G.attachdrop.isDragging(), true, '中途有 dragover 续命 → 不会被误清');
  eq(rows[1].classList.contains('file-into'), true, '高亮停在最新落点');
  win.dispatch('dragend', {});

  reset();
  shellEnv(1, 0, 0);
}

/* ================= 跑 ================= */
(async function run() {
  hitCases();
  await targetCases();
  dragVisual();
  await coordCases();
  await edgeCases();
  await dropCases();
  await uploadUrlCases();
  await concurrencyCases();
  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();
