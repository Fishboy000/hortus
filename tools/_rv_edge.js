// 「历史浏览」顺序冻结的边界检查：真跑 components/leftviews.js 与 app-side.js。
//
// _rv_order.js 盯的是主路径（点一条不换位、切走再回来才重排、在途重拉作废），
// 这里补的是容易漏的边角：
//   E1  0 条时不崩、空态、计数清空，之后有条目还能正常画
//   E2  已满 10 条时点开新节点：仍是 10 条，新的垫最后，尾部那条被挤出
//   E3  快照里的节点被删：不留空位，计数跟着减
//   E4  同一 id 同时在本机 recent 与 recent_nodes：只出现一次
//   E5  同一条连点 3 次：顺序不动，且后面的「真进来」还能重排（seq 没被顶死）
//   E6  键盘 ↑↓ 走的是冻结后的行序，不是新记录的顺序
//   E7  重拉在途时切走：迟到的那次不许改视图、不许改列表
//   E8  快速 进出 进出：只有最后一次的重拉生效
//   E9  列表项全没了 → 空态；复现一条 → 正常，不留旧空位
//   E10 从「收藏」切回（不是从树）：同样解冻重排
//   E11 listEl 缺失时不崩（防御）
//   E12 recent_nodes 给 20 条也只显示 10 条
//
// 用法：node tools/_rv_edge.js   （退出码 0 = 全过）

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
  };
}

function fakeEl(tag) {
  const node = {
    tag,
    listeners: {},
    children: [],
    style: {},
    dataset: {},
    tabIndex: 0,
    offsetWidth: 0,
    offsetParent: {},
    hidden: false,
    title: '',
    innerHTML: '',
    _text: '',
    classList: klass(),
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    appendChild(child) { node.children.push(child); return child; },
    append(...kids) { kids.forEach((k) => node.children.push(k)); },
    focus() { node._focused = true; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest() { return null; },
    fire(type, event) { for (const fn of node.listeners[type] || []) fn(event || {}); },
  };
  Object.defineProperty(node, 'textContent', {
    get() { return node._text; },
    set(v) { node._text = v; if (v === '') node.children.length = 0; },
  });
  return node;
}

const doc = {
  createTextNode: (t) => ({ text: t }),
  querySelectorAll: () => [],
  getElementById: () => null,
};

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
const ids = (listEl) => listEl.children.map((row) => Number(row.dataset.id));
const isEmptyState = (listEl) => listEl.children.length === 1
  && String(listEl.children[0].className).indexOf('side-empty') >= 0;

function deferred() {
  let resolve;
  const promise = new Promise((r) => { resolve = r; });
  return { promise, resolve };
}

function makeStore() {
  const state = {
    sideView: null, recent: [], recentLib: [], selectedId: null,
    index: new Map(), parentOf: new Map(), currentId: null,
  };
  const store = {
    get: () => state,
    setSideView: (v) => { state.sideView = v; },
    setRecentLib: (items) => { state.recentLib = items; },
    nodeOf: (id) => state.index.get(id),
    starredNodes: () => [],        // 只为让「切到收藏」这条路能走通，本文件不校验收藏
    pathNames: (id) => {
      const node = state.index.get(id);
      return node ? [node.name] : [];
    },
  };
  return { state, store };
}

function addNode(state, id) {
  state.index.set(id, { id, name: `N${id}`, type: 'note' });
}
function brief(state, id) {
  const node = state.index.get(id);
  return { id, name: node.name, type: node.type };
}

/* 装配：leftviews.js + app-side.js，网络回来的时机交给测试控制 */
function build(sideViewStart) {
  const { state, store } = makeStore();
  const dom = {
    sideTree: fakeEl('div'), sideRecent: fakeEl('div'),
    sideFav: fakeEl('div'), sideAttach: fakeEl('div'),
    recentList: fakeEl('div'), recentCount: fakeEl('span'),
    favList: fakeEl('div'), favCount: fakeEl('span'), starBtn: fakeEl('button'),
    tree: fakeEl('nav'),
  };
  const pendingLib = [];
  const box = { renderCount: 0 };

  /* 键盘导航按真实 DOM 兄弟关系走：冻结与否，看它取到谁 */
  const focusAdjacentRow = (rowEl, dir) => {
    const i = dom.recentList.children.indexOf(rowEl);
    if (i < 0) return null;
    return dom.recentList.children[i + dir] || null;
  };

  const G = {
    store,
    shell: { dom, view: { jumpTo: () => {} }, editor: { editing: false }, hoverTimer: 0,
      prefs: { fontSize: 16, recentLimit: 10 } },
    ui: {
      el: (tag, cls, text) => {
        const node = fakeEl(tag);
        node.className = cls || '';
        if (text !== undefined) node.textContent = text;
        return node;
      },
      ICONS: { folder: '[]' },
      focusAdjacentRow,
      toast: () => {},
    },
    sidebar: { renderTree: () => {}, filterRows: () => {} },
    features: { setActive: () => {} },
    apprail: { expandRail: () => {}, renderRail: () => {} },
    appnav: { jumpNote: () => {} },              // 左栏行点击现在交给 app-nav 打开
    icons: { html: () => '', fill: () => {} },   // 图标模块只出 SVG，测试不关心
    persist: { set: () => {} },
    appdata: {
      // 每次重拉各自带一份「网上回来的是什么」，互不干扰
      loadRecentLib: () => {
        const d = deferred();
        pendingLib.push(d);
        return d.promise.then((items) => store.setRecentLib(items || []));
      },
    },
  };
  const win = { Garden: G };
  new Function('window', 'document', JS('components/leftviews.js'))(win, doc);
  const realRender = G.leftviews.renderRecent;
  G.leftviews.renderRecent = (...args) => { box.renderCount += 1; return realRender(...args); };
  new Function('window', 'document', JS('app-side.js'))(win, doc);
  if (sideViewStart) store.setSideView(sideViewStart);
  return { state, store, G, side: G.appside, dom, pendingLib, box };
}

/* ---------------- E1 / E11：空列表与缺 DOM ---------------- */
function groupEmpty() {
  const { state, G } = build();
  const list = fakeEl('div');
  const count = fakeEl('span');
  const opts = { onOpen: () => {}, onEnter: () => {} };

  G.leftviews.renderRecent(list, count, opts);
  eq(isEmptyState(list), true, 'E1 一条都没有时给空态，不是白屏');
  eq(count.textContent, '', 'E1 计数清空');

  addNode(state, 7);
  state.recent = [brief(state, 7)];
  G.leftviews.renderRecent(list, count, opts);
  eq(ids(list), [7], 'E1 空态之后有条目能正常画');
  eq(count.textContent, '1 条', 'E1 计数跟着回来');

  let threw = null;
  try { G.leftviews.renderRecent(null, null, opts); } catch (err) { threw = err.message; }
  eq(threw, null, 'E11 传空 listEl 不抛错（防御，等价于 DOM 缺节点）');
}

/* ---------------- E2 / E12：10 条上限 ---------------- */
function groupLimit() {
  const { state, G } = build();
  const list = fakeEl('div');
  const count = fakeEl('span');
  const opts = { onOpen: () => {}, onEnter: () => {} };

  for (let id = 1; id <= 11; id += 1) addNode(state, id);
  state.recent = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((id) => brief(state, id));
  G.leftviews.renderRecent(list, count, opts);
  eq(ids(list), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 'E2 满 10 条先画满');

  // 点开第 11 条：本机 recent 顶到最前，前 10 里就挤掉了原来的第 10 条
  state.recent = [11, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((id) => brief(state, id));
  G.leftviews.renderRecent(list, count, opts);
  eq(ids(list), [1, 2, 3, 4, 5, 6, 7, 8, 9, 11], 'E2 仍 10 条，新的垫最后，不插到中间');
  eq(list.children.length, 10, 'E2 上限没有因为冻结而多出来');

  // 库里给 20 条也只显示 10 条
  const { state: s2, G: G2 } = build();
  for (let id = 1; id <= 20; id += 1) addNode(s2, id);
  s2.recent = [];
  s2.recentLib = Array.from({ length: 20 }, (_, i) => ({ id: i + 1, name: `N${i + 1}`, path: [`N${i + 1}`] }));
  const list2 = fakeEl('div');
  G2.leftviews.renderRecent(list2, fakeEl('span'), { onOpen: () => {}, onEnter: () => {} });
  eq(list2.children.length, 10, 'E12 recent_nodes 20 条只显示 10 条');
}

/* ---------------- E3 / E9：条目消失 ---------------- */
function groupDeleted() {
  const { state, G } = build();
  const list = fakeEl('div');
  const count = fakeEl('span');
  const opts = { onOpen: () => {}, onEnter: () => {} };

  for (const id of [1, 2, 3]) addNode(state, id);
  state.recent = [1, 2, 3].map((id) => brief(state, id));
  G.leftviews.renderRecent(list, count, opts);

  state.index.delete(2);                       // 删掉中间那条
  state.recent = [1, 3].map((id) => brief(state, id));
  G.leftviews.renderRecent(list, count, opts);
  eq(ids(list), [1, 3], 'E3 快照里的节点没了不留空位');
  eq(count.textContent, '2 条', 'E3 计数跟着减');

  state.index.delete(1); state.index.delete(3);
  state.recent = [];
  G.leftviews.renderRecent(list, count, opts);
  eq(isEmptyState(list), true, 'E9 全没了回到空态');

  addNode(state, 9);
  state.recent = [brief(state, 9)];
  G.leftviews.renderRecent(list, count, opts);
  eq(ids(list), [9], 'E9 之后复现一条，不残留旧行');
}

/* ---------------- E4：重复 id ---------------- */
function groupDup() {
  const { state, G } = build();
  const list = fakeEl('div');
  const opts = { onOpen: () => {}, onEnter: () => {} };
  for (const id of [1, 2]) addNode(state, id);
  state.recent = [1, 2].map((id) => brief(state, id));
  state.recentLib = [{ id: 1, name: 'N1', path: ['N1'] }, { id: 2, name: 'N2', path: ['N2'] }];
  G.leftviews.renderRecent(list, fakeEl('span'), opts);
  eq(ids(list), [1, 2], 'E4 本机与库里都有的 id 只出现一次，顺序不打架');
}

/* ---------------- E5 / E6 / E10：连点、键盘、从收藏切回 ---------------- */
async function groupClicks() {
  const { state, side, dom, pendingLib, box } = build();
  for (const id of [1, 2, 3]) addNode(state, id);
  state.recent = [1, 2, 3].map((id) => brief(state, id));

  side.setSideView('recent');
  await tick();
  eq(ids(dom.recentList), [1, 2, 3], 'E5 进视图先按手上数据画一屏');

  // 连点 3 次同一条（B 是第 2 行）：每次都会把 B 顶到本机 recent 最前
  for (let i = 0; i < 3; i += 1) {
    state.recent = [2, 1, 3].map((id) => brief(state, id));
    side.sideRowActions.onOpen(state.index.get(2));
    side.refreshSide();
  }
  eq(ids(dom.recentList), [1, 2, 3], 'E5 连点同一条 3 次，行一次都没动');

  // 键盘 ↓ 从第一行往下：走的是冻结后的行序（下一个是 2），不是新记录里的下一个（3）
  const first = dom.recentList.children[0];
  let picked = null;
  const realOpen = side.sideRowActions.onOpen;
  side.sideRowActions.onOpen = (node) => { picked = node.id; return realOpen(node); };
  first.fire('keydown', { key: 'ArrowDown', preventDefault: () => {} });
  side.sideRowActions.onOpen = realOpen;
  eq(picked, 2, 'E6 键盘 ↓ 取冻结顺序的下一条，不是新记录顺序的下一条');

  // 从收藏切回来（不是从树）：同样解冻重排
  const basePending = pendingLib.length;      // 开头那次重拉还挂着，这里只看增量
  side.setSideView('fav');
  side.setSideView('recent');
  await tick();
  eq(ids(dom.recentList), [2, 1, 3], 'E10 从收藏切回也解冻，按最新记录重排');
  eq(pendingLib.length, basePending + 1, 'E10 从收藏切回同样重拉一次');
  pendingLib.pop().resolve([{ id: 2, name: 'N2', path: ['N2'] },
                            { id: 1, name: 'N1', path: ['N1'] },
                            { id: 3, name: 'N3', path: ['N3'] }]);
  await tick(); await tick();
  eq(ids(dom.recentList), [2, 1, 3], 'E5 连点之后 seq 没被顶死，迟到的那次还能正常收尾');
}

/* ---------------- E7 / E8：在途重拉与快速进出 ---------------- */
async function groupRace() {
  const { state, side, dom, pendingLib, box } = build();
  for (const id of [1, 2, 3]) addNode(state, id);
  state.recent = [1, 2, 3].map((id) => brief(state, id));

  side.setSideView('recent');
  await tick();
  eq(pendingLib.length, 1, 'E7 进视图发了一次重拉');

  side.setSideView('tree');                    // 重拉还没回来就切走
  const before = ids(dom.recentList);
  pendingLib.shift().resolve([{ id: 3, name: 'N3', path: ['N3'] }]);
  await tick(); await tick();
  eq(ids(dom.recentList), before, 'E7 切走后迟到的那次不许改列表');
  eq(dom.sideTree.hidden, false, 'E7 也不许把视图翻回去');

  // 快速 进→出→进：两次重拉同时在途
  side.setSideView('recent');      // 第 2 次
  side.setSideView('tree');
  side.setSideView('recent');      // 第 3 次
  eq(pendingLib.length, 2, 'E8 两次真进来各发一次（前一次的在途没白等）');
  const p1 = pendingLib.shift();
  const p2 = pendingLib.shift();
  const beforeRender = box.renderCount;
  p1.resolve([{ id: 2, name: 'N2', path: ['N2'] }]);      // 过期的先回来，带的是旧顺序
  await tick(); await tick();
  eq(ids(dom.recentList), [1, 2, 3], 'E8 过期的那次回来不重排');
  eq(box.renderCount, beforeRender, 'E8 也不多画一次');
  p2.resolve([{ id: 3, name: 'N3', path: ['N3'] },        // 有效的那次后回来，顺序与旧的不同
              { id: 2, name: 'N2', path: ['N2'] },
              { id: 1, name: 'N1', path: ['N1'] }]);
  await tick(); await tick();
  eq(ids(dom.recentList), [3, 2, 1], 'E8 只有最后一次生效，按它带回的顺序画');
}

(async () => {
  console.log('E1/E11：空列表与缺 DOM');
  groupEmpty();
  console.log('E2/E12：10 条上限');
  groupLimit();
  console.log('E3/E9：条目消失');
  groupDeleted();
  console.log('E4：重复 id');
  groupDup();
  console.log('E5/E6/E10：连点、键盘、从收藏切回');
  await groupClicks();
  console.log('E7/E8：在途重拉与快速进出');
  await groupRace();
  console.log(`\n${passed} 通过，${failed} 失败`);
  process.exit(failed ? 1 : 0);
})();
