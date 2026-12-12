// 「历史浏览」列表顺序的一次性 DOM 级回归：真跑 components/leftviews.js 与 app-side.js。
//
// 盯的是四件容易写错的事：
//   ① 在列表里点开一条，**别人别动**：底层照旧记一次「刚打开」，但这一屏的行不许换位
//      （行会当着人的面挪走，想点第二条就点空了）；
//   ② 切走再进来才按最新记录重排，且重排要用重拉回来的 recent_nodes，不能是启动时那份；
//   ③ 那几十毫秒的「重拉」是异步的：人要是已经点了某一行，迟到的那次回来不许再动列表；
//   ④ 快照之后才冒出来的条目排在最后（它本来就不在这一屏的顺序里），消失的不占位。
//
// 用法：node tools/_rv_order.js   （退出码 0 = 全过）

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

/* 最小元素：够 leftviews 画行、app-side 切视图用 */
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

/* 一套 store：只实现 leftviews / app-side 真用到的那几个查询 */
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
    pathNames: (id) => {
      const node = state.index.get(id);
      return node ? [node.name] : [];
    },
  };
  return { state, store };
}

function addNode(state, id, name) {
  state.index.set(id, { id, name, type: 'note' });
}

function brief(state, id) {
  const node = state.index.get(id);
  return { id, name: node.name, type: node.type };
}

/* ---------------- A 组：左栏列表的顺序冻结（真跑 leftviews.js） ---------------- */
function groupA() {
  const { state, store } = makeStore();
  const GA = {
    store,
    ui: {
      el: (tag, cls, text) => {
        const node = fakeEl(tag);
        node.className = cls || '';
        if (text !== undefined) node.textContent = text;
        return node;
      },
      ICONS: { folder: '[]' },
      focusAdjacentRow: () => null,
    },
  };
  const win = { Garden: GA };
  new Function('window', 'document', JS('components/leftviews.js'))(win, doc);
  const lv = GA.leftviews;

  for (const [id, name] of [[1, 'A'], [2, 'B'], [3, 'C']]) addNode(state, id, name);
  state.recent = [1, 2, 3].map((id) => brief(state, id));

  const list = fakeEl('div');
  const count = fakeEl('span');
  const opts = { onOpen: () => {}, onEnter: () => {} };

  lv.renderRecent(list, count, opts);
  eq(ids(list), [1, 2, 3], '首屏按本机顺序画出来');
  eq(count.textContent, '3 条', '计数照旧');

  // 点开 C：底层会把它推到本机 recent 最前，此刻重画的顺序必须不变
  state.recent = [3, 1, 2].map((id) => brief(state, id));
  lv.renderRecent(list, count, opts);
  eq(ids(list), [1, 2, 3], '点了 C 之后当场重画，行不换位');

  state.selectedId = 3;
  lv.renderRecent(list, count, opts);
  eq(list.children.map((r) => r.classList.contains('active')), [false, false, true],
    '只有高亮跟着换，位置不动');

  // 新冒出来的条目排最后；快照里消失的不留空位
  addNode(state, 4, 'D');
  state.recent = [4, 3, 1].map((id) => brief(state, id));
  lv.renderRecent(list, count, opts);
  eq(ids(list), [1, 3, 4], 'B 被挤出列表后不留空位，新来的 D 垫在最后');

  // 切走再进来：解冻，按最新记录重排
  lv.resetOrder();
  lv.renderRecent(list, count, opts);
  eq(ids(list), [4, 3, 1], 'resetOrder 之后按最新记录重排');

  // 库里那份也在参与排序：本机没记过时以 lib 顺序为准
  state.recent = [];
  state.recentLib = [{ id: 2, name: 'B', path: ['B'] }, { id: 1, name: 'A', path: ['A'] }];
  lv.resetOrder();
  lv.renderRecent(list, count, opts);
  eq(ids(list), [2, 1], '只靠 recent_nodes 也能画，顺序照库里的');
}

/* ---------------- B 组：进出视图与在途重拉（真跑 app-side.js + leftviews.js） ---------------- */
function deferred() {
  let resolve;
  const promise = new Promise((r) => { resolve = r; });
  return { promise, resolve };
}

async function groupB() {
  const { state, store } = makeStore();
  for (const [id, name] of [[1, 'A'], [2, 'B'], [3, 'C']]) addNode(state, id, name);
  state.recent = [1, 2, 3].map((id) => brief(state, id));

  const dom = {
    sideTree: fakeEl('div'), sideRecent: fakeEl('div'),
    sideFav: fakeEl('div'), sideAttach: fakeEl('div'),
    recentList: fakeEl('div'), recentCount: fakeEl('span'),
    favList: fakeEl('div'), favCount: fakeEl('span'), starBtn: fakeEl('button'),
    tree: fakeEl('nav'),
  };
  const pendingLib = [];
  let nextLib = [];
  let renderCount = 0;

  const G = {
    store,
    shell: {
      dom,
      view: { jumpTo: () => {} },
      editor: { editing: false },
      hoverTimer: 0,
      prefs: { fontSize: 16, recentLimit: 10 },
    },
    ui: {
      el: (tag, cls, text) => {
        const node = fakeEl(tag);
        node.className = cls || '';
        if (text !== undefined) node.textContent = text;
        return node;
      },
      ICONS: { folder: '[]' },
      focusAdjacentRow: () => null,
      toast: () => {},
    },
    sidebar: { renderTree: () => {}, filterRows: () => {} },
    features: { setActive: () => {} },
    apprail: { expandRail: () => {}, renderRail: () => {} },
    appnav: { jumpNote: () => {} },              // 左栏行点击现在交给 app-nav 打开
    icons: { html: () => '', fill: () => {} },   // 图标模块只出 SVG，测试不关心
    persist: { set: () => {} },
    appdata: {
      // 真实现是 api.recent() → store.setRecentLib；这里把「网络何时回来」交给测试
      loadRecentLib: () => {
        const d = deferred();
        pendingLib.push(d);
        return d.promise.then(() => store.setRecentLib(nextLib));
      },
    },
  };
  const win = { Garden: G };
  new Function('window', 'document', JS('components/leftviews.js'))(win, doc);
  const realRender = G.leftviews.renderRecent;
  G.leftviews.renderRecent = (...args) => { renderCount += 1; return realRender(...args); };
  new Function('window', 'document', JS('app-side.js'))(win, doc);

  const side = G.appside;
  eq(ids(dom.recentList), [], '还没进视图时列表是空的');

  side.setSideView('recent');
  await tick();
  eq(ids(dom.recentList), [1, 2, 3], '进「历史浏览」先用手上的数据画一屏');
  eq(pendingLib.length, 1, '进视图顺手发了一次「重拉最近访问」');

  // 用户点了 C：记录照旧（本机 recent 顶到前面），这一屏不许动
  state.recent = [3, 1, 2].map((id) => brief(state, id));
  side.sideRowActions.onOpen(state.index.get(3));
  side.refreshSide();
  eq(ids(dom.recentList), [1, 2, 3], '点了 C 之后列表顺序保持稳定');

  // 进视图时发出去的那次重拉现在才回来：人已经点过，回来也不许重排
  const before = renderCount;
  nextLib = [{ id: 3, name: 'C', path: ['C'] }, { id: 1, name: 'A', path: ['A'] },
             { id: 2, name: 'B', path: ['B'] }];
  pendingLib.shift().resolve();
  await tick(); await tick();
  eq(renderCount, before, '点过行之后，在途的重拉不再重画列表');
  eq(ids(dom.recentList), [1, 2, 3], '迟到的那次也没把行挪走');

  // 停在同一个视图上再点一次：只重画，顺序仍冻结，也不再发请求
  side.setSideView('recent');
  await tick();
  eq(ids(dom.recentList), [1, 2, 3], '再点一次「历史浏览」不重排');
  eq(pendingLib.length, 0, '同视图重进不重复请求');

  // 切走再回来：解冻，先按手上数据重排
  side.setSideView('tree');
  side.setSideView('recent');
  await tick();
  eq(ids(dom.recentList), [3, 1, 2], '切走再回来按最新记录重排');
  eq(pendingLib.length, 1, '每次真进来都重拉一次库里的最近访问');

  // 重拉回来的顺序与启动时那份不同：回来后仍要按新的一份画
  nextLib = [{ id: 1, name: 'A', path: ['A'] }, { id: 3, name: 'C', path: ['C'] },
             { id: 2, name: 'B', path: ['B'] }];
  pendingLib.shift().resolve();
  await tick(); await tick();
  eq(ids(dom.recentList), [1, 3, 2], '用重拉回来的 recent_nodes，不是启动时那份');
}

(async () => {
  console.log('A 组：顺序冻结');
  groupA();
  console.log('B 组：进出视图与在途重拉');
  await groupB();
  console.log(`\n${passed} 通过，${failed} 失败`);
  process.exit(failed ? 1 : 0);
})();
