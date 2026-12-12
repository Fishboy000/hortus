// 多选「调用链」回归：真跑 app-side.js 的 onSelect + nodemulti.js，补 _ms_sel.js 测不到的一段。
//
// _ms_sel.js 只调 nodemulti.pick()，起点是「已经有一项选中」的理想状态。真实链路里
// 点击先进 app-side 的 onSelect，而 Ctrl/Shift 这条路**不设主选中**；于是「只选出一项」
// 时既没有 .sel（只标 2 项以上）也没有 .active，那一行全无反馈，看着像 Shift 失灵。
// 点过空白之后 anchor 被清空，Shift 首击必然落到这个状态。
//
// 用法：node tools/_ms_chain.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const JS = (n) => fs.readFileSync(path.join(__dirname, '..', 'web', 'js', n), 'utf8');

function klass() {
  const s = new Set();
  return { add: (...n) => n.forEach((x) => s.add(x)), remove: (...n) => n.forEach((x) => s.delete(x)),
    contains: (n) => s.has(n), toggle: (n, on) => { if (on === undefined ? !s.has(n) : on) s.add(n); else s.delete(n); }, _s: s };
}

const parentOf = new Map([[1, null], [11, 1], [111, 11], [2, null], [3, null]]);
const nodes = new Map([[1, '工作'], [11, '周报'], [111, '月报'], [2, '生活'], [3, '读书']].map(([id, name]) => [id, { id, name, children: [] }]));
const rows = [1, 11, 111, 2, 3].map((id) => ({ classList: klass(), dataset: { id: String(id), name: nodes.get(id).name }, offsetParent: {} }));

const treeEl = { querySelectorAll: () => rows };
const state = { parentOf, tree: [], selectedId: null, currentId: null, filterQ: '', activeTags: [], tagHits: [] };

const G = {};
const win = { Garden: G };
const doc = { body: { classList: klass() }, querySelectorAll: () => rows, addEventListener() {}, removeEventListener() {} };

G.store = {
  get: () => state,
  nodeOf: (id) => nodes.get(Number(id)) || null,
  childrenOf: (id) => [...parentOf.entries()].filter(([, p]) => p === id).map(([c]) => nodes.get(c)),
  setSelected: (id) => { state.selectedId = id; },
};
G.ui = { toast() {}, el: () => ({ appendChild() {}, append() {}, classList: klass(), style: {}, dataset: {} }), ICONS: {}, focusAdjacentRow: () => null, failCard: () => ({}) };
const selects = [];
G.shell = {
  dom: { tree: treeEl },
  tagHits: [],
  // 真链路里 select() → refreshActive() → nodemulti.repaint()（主选中变了，sel 判据跟着变）
  view: { select: (n) => { state.selectedId = n.id; selects.push(n.id); G.nodemulti.repaint(); },
    navigate() {}, jumpTo() {}, renderCrumbs() {} },
};
G.sidebar = { renderTree: (el2, opts) => { G.__opts = opts; }, filterRows() {}, resetExpanded() {} };
G.treedrag = { resync() {}, isDragging: () => false };
G.attachinline = null;

const load = (src) => new Function('window', 'document', 'console', src);
load(JS('components/nodemulti.js'))(win, doc, console);
load(JS('app-side.js'))(win, doc, console);

G.nodemulti.bind({ treeEl });
G.appside.renderTree();
const opts = G.__opts;

let passed = 0;
let failed = 0;
function report(label, actual, expect) {
  const ok = JSON.stringify(actual) === JSON.stringify(expect);
  if (ok) passed += 1; else failed += 1;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}  ${ok ? '' : `期望 ${JSON.stringify(expect)} 实际 ${JSON.stringify(actual)}`}`);
  if (!ok) process.exitCode = 1;
}

function selRows() {
  return rows.filter((r) => r.classList.contains('sel')).map((r) => Number(r.dataset.id)).sort();
}

console.log('--- 普通点击 → Shift ---');
opts.onSelect(nodes.get(1), {});
report('普通点「工作」→ 集合 [1]', G.nodemulti.list(), [1]);
report('单项由 .active 负责，不涂 sel', selRows(), []);
opts.onSelect(nodes.get(3), { shiftKey: true });
report('Shift 点「读书」→ [1,2,3]', G.nodemulti.list().sort(), [1, 2, 3]);
report('三行都涂上 sel', selRows(), [1, 2, 3]);

console.log('--- 冷启动直接 Shift（点过空白之后的常态） ---');
G.nodemulti.clear();
state.selectedId = null;
selects.length = 0;
opts.onSelect(nodes.get(3), { shiftKey: true });
report('没先普通点就 Shift → 选中它自己', G.nodemulti.list(), [3]);
report('这一项也得涂色，否则点了等于没反应', selRows(), [3]);
report('而且不碰正文：Ctrl/Shift 不该触发 flush', selects, []);

console.log('--- 先按住 Shift 直接点两行 ---');
G.nodemulti.clear();
state.selectedId = null;
selects.length = 0;
opts.onSelect(nodes.get(1), { shiftKey: true });
report('首次 Shift 落「工作」→ 它自己亮（不是「点了没反应」）', selRows(), [1]);
opts.onSelect(nodes.get(3), { shiftKey: true });
report('第二次 Shift 落「读书」→ 拉成 [1,2,3]', G.nodemulti.list().sort(), [1, 2, 3]);
report('三行一起亮', selRows(), [1, 2, 3]);
report('全程不碰正文', selects, []);

console.log('--- 已有 anchor 时 Shift ---');
opts.onSelect(nodes.get(1), {});
selects.length = 0;
opts.onSelect(nodes.get(3), { shiftKey: true });
report('多选正常扩成 [1,2,3]', G.nodemulti.list().sort(), [1, 2, 3]);
report('多选时不额外切正文（select 只在上一击被调过）', selects, []);

console.log(failed ? `\nFAILED ${failed}` : `\nOK  passed=${passed} failed=${failed}`);
process.exit(failed ? 1 : 0);
