// 点空白取消选择 + 左树空白双击新建的一次性 DOM 级回归：真跑 views/deselect.js
//（判定 + 绑定）与 views/edit.js::clearSelection（回到当前文件夹 / 切欢迎页 / 不碰展开态）。
//
// 盯的是五件容易写错的事：
//   ① 什么算空白——只有左树的行外区域。节点行、附件行不算（它们自己有 click，
//      节点行 dblclick 是进入、附件行 dblclick 是进引用），正文整块也不参与：
//      那边点哪儿都可能是在选词、放光标、点链接；
//   ② 拖拽中一律不动，否则松手那一次 click / dblclick 会被当成点空白；
//   ③ 单击取消后必须回到「当前文件夹」而不是留在旧正文里，且**不推最近访问、不写库**；
//   ④ 正文没保存上时宁可不动（返回 false、已 toast），也不能把草稿清掉；
//   ⑤ 双击空白走 createNode，但节点行 / 非左键 / 拖拽中都不许误新建。
//
// 用法：node tools/_ds_blank.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const JS = (name) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', name), 'utf8');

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

/* 最小元素：够 deselect 绑定、edit 的重画与行高亮用 */
function fakeEl(tag) {
  const node = {
    tag,
    listeners: {},
    children: [],
    style: {},
    dataset: {},
    classList: klass(),
    innerHTML: '',
    textContent: '',
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    appendChild(child) { node.children.push(child); return child; },
    append() {},
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest() { return null; },                    // 真 DOM 元素都有；空白处就是「不落在任何 .node 里」
    fire(type, target, button) {
      for (const fn of node.listeners[type] || []) fn({ target, button: button === undefined ? 0 : button });
    },
  };
  return node;
}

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
const tick = () => new Promise((r) => setTimeout(r, 0));

/* ================= A 组：空白判定（真跑 deselect.js） ================= */
const treeA = fakeEl('nav');
const bodyA = fakeEl('div');
/* 内容块判定：源码把「节点行 + 附件组 + 引用组 + 空态」写成一个选择器串，
   假元素要按逗号拆开认，别只认精确的 '.node'。 */
const hits = (sel, cls) => String(sel).split(',').map((s) => s.trim()).includes(cls);
const rowA = { closest: (sel) => (hits(sel, '.node') ? rowA : null) };
const headA = { closest: (sel) => (hits(sel, '.att-group') ? headA : null) };   // 附件组头
const emptyA = { closest: (sel) => (hits(sel, '.list-empty') ? emptyA : null) };

const calls = { cancel: 0, star: 0, hover: 0, create: 0 };
let cancelRet = true;

const GA = {
  shell: {
    dom: { tree: treeA, body: bodyA },
    editor: { editing: false },
    view: { clearSelection: async () => { calls.cancel += 1; return cancelRet; } },
  },
  appside: { refreshStar: () => { calls.star += 1; } },
  hovercard: { hide: () => { calls.hover += 1; } },
  appnode: { createNode: async () => { calls.create += 1; } },
  treedrag: { isDragging: () => false },
  attachdrag: { isDragging: () => false },
};

const docA = { getElementById: () => null };
const winA = { Garden: GA };
new Function('window', 'document', 'console', JS('views/deselect.js'))(winA, docA, console);
GA.deselect.bind();

function resetA() {
  calls.cancel = 0; calls.star = 0; calls.hover = 0; calls.create = 0;
  cancelRet = true;
  bodyA.listeners = {};
  treeA.listeners = {};
  GA.deselect.bind();
}

(async () => {
  console.log('左树空白');
  resetA();
  treeA.fire('click', treeA);
  await tick();
  eq(calls.cancel, 1, '点在树的空白处 → 取消选择');
  eq(calls.star, 1, '顺手把 ☆ 收起来');
  eq(calls.hover, 1, '悬停卡也一并收起');

  resetA();
  treeA.fire('click', rowA);
  await tick();
  eq(calls.cancel, 0, '点在节点行上不算空白（行自己有 click 逻辑）');

  console.log('正文区不参与');
  resetA();
  eq((bodyA.listeners.click || []).length, 0, '正文容器上不挂 click 监听（范围只有左树空白）');
  bodyA.fire('click', bodyA);
  await tick();
  eq(calls.cancel, 0, '点正文容器本体（padding / 正文块下方留白）也不取消');

  resetA();
  const para = { closest: () => null };
  bodyA.fire('click', para);
  await tick();
  eq(calls.cancel, 0, '点正文段落同样不取消（选词、放光标、点链接都不该换掉正文）');

  console.log('左树空白双击新建');
  resetA();
  treeA.fire('click', treeA);
  treeA.fire('dblclick', treeA);
  await tick();
  eq(calls.create, 1, '完整双击手势（先两下 click，再 dblclick）→ 只新建一次');

  resetA();
  treeA.fire('dblclick', rowA);
  await tick();
  eq(calls.create, 0, '双击节点行不新建（那是进入 / 就地展开）');

  resetA();
  treeA.fire('dblclick', headA);
  await tick();
  eq(calls.create, 0, '双击附件组头不新建（组头不是空白，双击它曾是「双击附件被拦」的根源）');

  resetA();
  treeA.fire('dblclick', emptyA);
  await tick();
  eq(calls.create, 0, '双击空态提示不新建（那是画出来的内容，不是空白）');

  resetA();
  treeA.fire('dblclick', treeA, 2);
  await tick();
  eq(calls.create, 0, '非左键双击不新建');

  resetA();
  GA.treedrag.isDragging = () => true;
  treeA.fire('dblclick', treeA);
  await tick();
  eq(calls.create, 0, '拖拽中不新建（松手那一下 dblclick 不算空白）');
  GA.treedrag.isDragging = () => false;

  resetA();
  bodyA.fire('dblclick', bodyA);
  await tick();
  eq(calls.create, 0, '正文区双击不新建（范围只有左树）');

  console.log('拖拽与非左键');

  resetA();
  GA.treedrag.isDragging = () => true;
  treeA.fire('click', treeA);
  await tick();
  eq(calls.cancel, 0, '拖拽中不取消（松手那一次 click 不算点空白）');
  GA.treedrag.isDragging = () => false;

  resetA();
  treeA.fire('click', treeA, 2);
  await tick();
  eq(calls.cancel, 0, '非左键不取消');

  console.log('没取消成时');
  resetA();
  cancelRet = false;
  treeA.fire('click', treeA);
  await tick();
  eq(calls.star, 0, '正文没保存上（clearSelection 返回 false）→ 连 ☆ 都不刷');

  console.log('反向验证');
  const src = JS('views/deselect.js');
  const guard = "return !!(target && target.closest && !target.closest(CONTENT));";
  const patched = src.replace(guard, 'return !!(target && target.closest);');
  if (patched === src) throw new Error('反向验证：没找到内容块守卫，探针需同步');
  const treeC = fakeEl('nav');
  const callsC = { create: 0 };
  const GAC = {
    shell: { dom: { tree: treeC } },
    appnode: { createNode: async () => { callsC.create += 1; } },
    treedrag: { isDragging: () => false },
    attachdrag: { isDragging: () => false },
  };
  new Function('window', 'document', 'console', patched)(
    { Garden: GAC }, { getElementById: () => null }, console);
  GAC.deselect.bind();
  treeC.fire('dblclick', rowA);
  await tick();
  eq(callsC.create, 1, '反向验证：去掉行守卫后双击节点行会误新建 → 守卫确实在起作用');

  /* ================= B 组：clearSelection（真跑 edit.js） ================= */
  const treeB = fakeEl('nav');
  const rowsB = [
    { classList: klass(), dataset: { id: '1' } },
    { classList: klass(), dataset: { id: '2' } },
  ];
  rowsB[0].classList.add('active');
  treeB.querySelectorAll = () => rowsB;

  const stateB = { selectedId: 1, currentId: 1, stats: { nodes: 2, content_nodes: 1, chars: 40 } };
  const nodesB = new Map([
    [1, { id: 1, name: '工作', children: [{ id: 2, name: '生活' }] }],
    [2, { id: 2, name: '生活', children: [] }],
  ]);
  const contentsB = new Map([[1, '文件夹自己的正文']]);
  const callsB = { recent: 0, touch: 0, clearMulti: 0, reset: 0, welcome: 0, restore: 0, load: 0, toasts: 0, multiPaint: 0 };
  let multiB = 0;                            // 多选集大小：Ctrl 点出来的高亮可以没有主选中

  const storeB = {
    get: () => stateB,
    nodeOf: (id) => nodesB.get(id) || null,
    contentOf: (id) => contentsB.get(id),
    setContent: () => {},
    setSelected: (id) => { stateB.selectedId = id; },
    pushRecent: () => { callsB.recent += 1; },
  };

  const GB = {
    store: storeB,
    api: { api: { detail: async () => null, touchRecent: () => { callsB.touch += 1; return Promise.resolve(); } } },
    markdown: { renderMarkdown: () => '' },
    ui: {
      el: () => fakeEl('div'),
      clear: () => {},
      ICONS: { home: '' },
      toast: () => { callsB.toasts += 1; },
      bodyChars: (text) => {
        const src = String(text || '');
        const cjk = (src.match(/[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g) || []).length;
        return cjk + (src.match(/[A-Za-z0-9]+/g) || []).length;
      },
    },
    attachview: { bind: () => {}, load: () => {}, openWiki: () => {}, jumpAnchor: () => {} },
    attlinks: { bind: () => {}, hydrate: () => {} },
    docview: { render: () => {} },
    loadfailview: { isActive: () => false, hide: () => {} },
    // 标题下的实时字数在 components/headcount.js；本探针只关心「点空白取消选择」
    headcount: { create: () => ({ paint: () => {}, refresh: () => {}, schedule: () => {}, bindSelection: () => {} }) },
    textstat: { count: () => ({ blank: true, words: 0, chars: 0, minutes: 0 }) },
    rightpanel: { renderToc: () => {}, renderBacklinks: () => {}, renderOutlinks: () => {} },
    lockedview: { show: () => {}, render: () => {} },
    sidebar: { resetExpanded: () => { callsB.reset += 1; } },
    welcome: {
      paint: () => { callsB.welcome += 1; },
      restoreChrome: () => { callsB.restore += 1; },
    },
    nodemulti: {
      clear: () => { callsB.clearMulti += 1; multiB = 0; },
      size: () => multiB,
      repaint: () => { callsB.multiPaint += 1; },   // refreshActive 收尾时会重算 .sel
    },
  };

  let flushRet = true;
  const editorB = {
    dirty: false, locked: false, mode: 'preview',
    flush: async () => flushRet,
    load: () => { callsB.load += 1; },
    render: () => {},
    clear: () => {},
  };
  const bodyB = fakeEl('div');
  const modeEl = fakeEl('div');
  const docB = { getElementById: () => modeEl };

  const winB = { Garden: GB };
  new Function('window', 'document', 'console', JS('views/edit.js'))(winB, docB, console);
  const viewB = GB.editView.createView({
    bodyEl: bodyB, editor: editorB, crumbsEl: fakeEl('div'),
    titleEl: fakeEl('h1'), metaEl: fakeEl('div'), modeToggleEl: modeEl, treeEl: treeB,
    onRenderTree: () => {}, onRenderRecent: () => {}, onToggleTag: () => {},
    onClearTags: () => {}, onWrite: () => {},
  });

  function resetB() {
    stateB.selectedId = 1;
    stateB.currentId = 1;
    multiB = 0;
    flushRet = true;
    editorB.dirty = false;
    callsB.recent = 0; callsB.touch = 0; callsB.clearMulti = 0;
    callsB.reset = 0; callsB.welcome = 0; callsB.restore = 0;
    callsB.load = 0; callsB.toasts = 0; callsB.multiPaint = 0;
    rowsB.forEach((row, i) => row.classList.toggle('active', i === 0));
  }

  console.log('正文回到当前文件夹');
  resetB();
  const okFolder = await viewB.clearSelection();
  eq(okFolder, true, '取消成功');
  eq(stateB.selectedId, null, '主选中被清掉');
  eq(callsB.clearMulti, 1, '多选集也一起清（否则菜单还会显示「N 项」）');
  eq(rowsB.map((r) => r.classList.contains('active')), [false, false], '树上不再有高亮行');
  eq(callsB.load, 1, '正文重新载入成「当前文件夹」自己的内容');
  eq(callsB.recent, 0, '不推最近访问（用户并没有打开这个文件夹）');
  eq(callsB.touch, 0, '不写库（点一下空白不该产生一次 touch_recent）');
  eq(callsB.reset, 0, '不收起就地展开的层——点一下空白不该让树塌回去');
  eq(callsB.welcome, 0, '当前在文件夹里，不该跳到欢迎页');
  eq(callsB.restore, 1, '离开欢迎页时恢复笔记标题栏与右栏');

  console.log('在根目录');
  resetB();
  stateB.currentId = null;
  await viewB.clearSelection();
  eq(callsB.welcome, 1, '根目录下取消选择 → 回欢迎页');
  eq(stateB.selectedId, null, '主选中照样清掉');

  console.log('只有多选、没有主选中');
  resetB();
  stateB.selectedId = null;
  multiB = 2;
  eq(await viewB.clearSelection(), true, 'Ctrl 点出来的一串高亮也能收掉（哪怕主选中是空的）');
  eq(callsB.clearMulti, 1, '多选集真的被清——只清主选中，星星还亮着');

  console.log('本来就没选中');
  resetB();
  stateB.selectedId = null;
  eq(await viewB.clearSelection(), false, '无选中 → 直接返回 false，不做无意义的 flush 与重画');
  eq(callsB.load, 0, '正文没被重载');
  eq(callsB.clearMulti, 0, '多选集也没动');

  console.log('正文没保存上');
  resetB();
  flushRet = false;
  editorB.dirty = true;
  eq(await viewB.clearSelection(), false, '保存不上去就不取消');
  eq(stateB.selectedId, 1, '选中保持原样（草稿还在这条正文里）');
  eq(callsB.toasts, 1, '并且明确告知要先按 Ctrl+S');

  console.log(failed ? `\nFAILED ${failed}` : `\nOK  passed=${passed} failed=${failed}`);
  process.exit(failed ? 1 : 0);
})();
