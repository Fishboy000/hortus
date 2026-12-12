// 多选选择集的一次性 DOM 级回归：真跑 nodemulti.js（连真 store 语义的假 store + 最小 DOM）。
// 盯的是四件容易写错的事：Ctrl 增删不能换正文、父子同时选中要剪、范围选只认可见行、
// 拖拽要搬哪些。右键菜单与批量提交由 tools/_ms_menu.js 单独盯。
//
// 用法：node tools/_ms_sel.js   （退出码 0 = 全过）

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

/* ---------------- 假树：1 工作 > 11 周报 > 111 月报；2 生活；3 读书 ---------------- */
const parentOf = new Map([[1, null], [11, 1], [111, 11], [2, null], [3, null]]);
const names = { 1: '工作', 11: '周报', 111: '月报', 2: '生活', 3: '读书' };
const nodes = new Map(Object.keys(names).map((id) => [Number(id),
  { id: Number(id), name: names[id], children: [] }]));

function row(id, hidden) {
  return {
    classList: klass(),
    dataset: { id: String(id), name: names[id] },
    offsetParent: hidden ? null : {},
  };
}
const rows = [row(1), row(11), row(111), row(2), row(3)];

const treeEl = {
  querySelectorAll: (sel) => (sel.includes('att-inline-row') ? rows : rows),
};

const state = { parentOf, tree: [] };
const store = {
  get: () => state,
  nodeOf: (id) => nodes.get(Number(id)) || null,
  childrenOf: (id) => [1, 11, 111, 2, 3]
    .filter((nid) => parentOf.get(nid) === Number(id))
    .map((nid) => nodes.get(nid)),
};

const toasts = [];
const G = {};
function load(src) {
  return new Function('window', 'document', 'console', src);
}
const doc = { body: { classList: klass() }, querySelectorAll: () => rows };
const win = { Garden: G };

G.store = store;
G.ui = { toast: (text) => toasts.push(text), el: () => ({ appendChild() {}, append() {} }) };
load(JS('components/nodemulti.js'))(win, doc, console);
const M = G.nodemulti;
M.bind({ treeEl });

/* 真链路里点一行 = nodemulti.only(id) + view.select(id)。select 末尾的 refreshActive()
   会调一次 repaint，把「主选中已变」这件事补上；单测照做一遍，否则单项会留下 .sel。 */
function onlyAs(id) {
  M.only(id);
  state.selectedId = id;
  M.repaint();
}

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
function selRows() {
  return rows.filter((r) => r.classList.contains('sel')).map((r) => Number(r.dataset.id));
}

/* ---------------- 场景 ---------------- */
console.log('单选收窄');
onlyAs(2);
eq(M.list(), [2], '普通点击后集合里只有这一行');
eq(selRows(), [], '只有一项时不涂 sel（.active 已经够显眼）');

console.log('Ctrl 增删');
M.pick(nodes.get(3), { ctrlKey: true });
eq(M.list().sort(), [2, 3], 'Ctrl 点第二个 → 加进来');
eq(selRows().sort(), [2, 3], '两项以上才涂 sel');
M.pick(nodes.get(3), { ctrlKey: true });
eq(M.list(), [2], '再 Ctrl 点一次 → 摘掉');
eq(selRows(), [], '剩一项时 sel 撤销');

console.log('父子剪枝');
onlyAs(1);
eq(M.pick(nodes.get(11), { ctrlKey: true }), false, '上级已选中 → 子项加不进去');
eq(M.list(), [1], '集合不变');
eq(toasts[toasts.length - 1].includes('上级'), true, '并且告知「子项会跟着一起走」');
onlyAs(111);
M.pick(nodes.get(1), { ctrlKey: true });
eq(M.list(), [1], '选了子项再选上级 → 留下上级，子项被替换掉');

console.log('Shift 范围（只认可见行）');
onlyAs(1);
M.pick(nodes.get(3), { ctrlKey: false, shiftKey: true });
eq(M.list().sort(), [1, 2, 3], '从「工作」到「读书」跨层选中，父子的后代被剪掉');
rows[3].offsetParent = null;                       // 「生活」被过滤词藏起来
onlyAs(1);
M.pick(nodes.get(3), { shiftKey: true });
eq(M.list().sort(), [1, 3], '藏起来的那行不在范围里');
rows[3].offsetParent = {};

console.log('先按住 Shift 再点（点过空白之后的常态）');
M.clear();
state.selectedId = null;
M.pick(nodes.get(1), { shiftKey: true });
eq(M.list(), [1], '首次 Shift 没有起点 → 以它自己起头，不当场空手');
M.pick(nodes.get(3), { shiftKey: true });
eq(M.list().sort(), [1, 2, 3], '第二次 Shift 从那一行拉出范围（起点不再被清成 null）');
M.pick(nodes.get(2), { shiftKey: true });
eq(M.list().sort(), [1, 2], '第三次 Shift 仍从同一个起点收窄 —— anchor 固定，终点才动');

console.log('全选');
M.selectAll();
eq(M.list().sort(), [1, 2, 3], 'Ctrl+A 全选后仍是反链（11/111 含在 1 里）');

console.log('签名与拖拽集合');
onlyAs(1);
M.pick(nodes.get(2), { ctrlKey: true });
eq(M.signature(), '1,2', '签名与顺序无关，换一组就变——删除闸门靠它认人');
eq(M.dragSet(nodes.get(2)), [1, 2].filter((id) => M.has(id)), '拖选中行 → 整组');
eq(M.dragSet(nodes.get(3)), [3], '拖没选中的行 → 只搬它自己');
onlyAs(2);
eq(M.dragSet(nodes.get(2)), [2], '只选了一项 → 不是整组');

console.log('重拉树后清理');
onlyAs(2);
M.pick(nodes.get(3), { ctrlKey: true });
nodes.delete(3);
M.pruneMissing();
eq(M.list(), [2], '已经不存在的 id 不留（否则菜单会显示搬不动的数）');

console.log(failed ? `\nFAILED ${failed}` : `\nOK  passed=${passed} failed=${failed}`);
process.exit(failed ? 1 : 0);
