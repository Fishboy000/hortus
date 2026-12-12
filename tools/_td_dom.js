// 拖拽落位的一次性 DOM 级回归：真实执行 web/js/components/treedrop.js，断言命中判定与落位计划。
//
// 为什么要跑真的：星标夹取在前端（treedrop.clampStar）和后端（core/tree.py::_star_bounds）
// 各有一份，两边算得不一样，插入线就会撒谎。下面几组数字**直接取自后端单测**
// tests/test_tree_boundary.py::TestInsertOrdered 验证过的同一组输入，两边必须对得上：
//   同层 [A*, B, C, D]（A 星标）
//   普通节点 index=0   → 落点 1（不能插到星标前面）
//   普通节点 index=2   → 落点 2
//   普通节点 index=999 → 落点 4（夹到末尾）
//   星标节点 index=3   → 落点 1（只能落在星标组末尾）
//
// 用法：node tools/_td_dom.js   （退出码 0 = 全过）

'use strict';
const fs = require('fs');
const path = require('path');

const SRC = path.join(__dirname, '..', 'web', 'js', 'components', 'treedrop.js');

/* ---------------- 假 store：只给 treedrop 要用的三样 ---------------- */
const TREE = [
  { id: 1, name: '工作', is_starred: true, children: [
    { id: 11, name: '周报', is_starred: false, children: [] },
    { id: 12, name: '月报', is_starred: false, children: [] },
  ] },
  { id: 2, name: '生活', is_starred: false, children: [] },
  { id: 3, name: '读书', is_starred: false, children: [] },
  { id: 4, name: '杂项', is_starred: false, children: [] },
];

const parentOf = new Map([[1, null], [2, null], [3, null], [4, null], [11, 1], [12, 1]]);
const index = new Map();
const walk = (nodes, parent) => {
  for (const node of nodes) {
    index.set(node.id, node);
    parentOf.set(node.id, parent);
    walk(node.children || [], node.id);
  }
};
walk(TREE, null);

const store = {
  get: () => ({ parentOf }),
  nodeOf: (id) => index.get(Number(id)) || null,
  kidsOfFolder: (id) => (id === null ? TREE : (index.get(Number(id)) || { children: [] }).children),
};

/* ---------------- 假 DOM：行按 30px 高依次排下去 ---------------- */
const ROW_H = 30;
function fakeRow(id, name, top) {
  return {
    dataset: { id: String(id), name },
    offsetParent: {},
    getBoundingClientRect: () => ({ top, bottom: top + ROW_H, left: 0, right: 200, height: ROW_H }),
  };
}

// 四行：工作(0-30) 生活(30-60) 读书(60-90) 杂项(90-120)；容器到 300 高，下面全是空白
const rows = [
  fakeRow(1, '工作', 0),
  fakeRow(2, '生活', 30),
  fakeRow(3, '读书', 60),
  fakeRow(4, '杂项', 90),
];
const treeEl = {
  getBoundingClientRect: () => ({ top: 0, bottom: 300, left: 0, right: 220, height: 300 }),
  // 组（附件 / 引用）与节点行走两种选择器：没有组时返回空，别把节点行误当成组
  querySelectorAll: (sel) => (String(sel).includes('group') ? [] : rows),
  querySelector: () => null,                       // 没有附件组
};

/* 树内组（附件 / 引用）在 hitAttachment 里统一按 querySelectorAll('.att-group, .ref-group') 取；
   节点行仍走另一个分支，所以假容器要按选择器分流，不能一律返回 rows。 */
function withGroups(groups) {
  return Object.assign({}, treeEl, {
    querySelectorAll: (sel) => (String(sel).includes('group') ? groups : rows),
  });
}
const treeWithAttach = withGroups([
  { getBoundingClientRect: () => ({ top: 120, bottom: 200, left: 0, right: 220 }) },
]);
const treeWithRef = withGroups([
  { getBoundingClientRect: () => ({ top: 120, bottom: 200, left: 0, right: 220 }) },
]);
// 「工作」就地展开的样子：子行紧跟在它下面，用来验「拖进自己的子树」
const treeExpanded = Object.assign({}, treeEl, {
  querySelectorAll: (sel) => (String(sel).includes('group')
    ? []
    : [fakeRow(1, '工作', 0), fakeRow(11, '周报', 30)]),
});

/* ---------------- 加载被测模块 ---------------- */
const win = { Garden: { store } };
new Function('window', fs.readFileSync(SRC, 'utf8'))(win);
const drop = win.Garden.treedrop;

/* ---------------- 断言器 ---------------- */
let failed = 0;
let passed = 0;

function eq(actual, expected, label) {
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a === e) {
    passed += 1;
    console.log(`  ok   ${label}`);
  } else {
    failed += 1;
    console.log(`  FAIL ${label}\n       期望 ${e}\n       实际 ${a}`);
  }
}

const nodeA = store.nodeOf(1);
const nodeB = store.nodeOf(2);
const nodeD = store.nodeOf(4);
const nodeA1 = store.nodeOf(11);

/* ---------------- 1. 三区命中 ---------------- */
console.log('三区命中（行高 30，中间区 12px）');
eq(drop.zoneAt(treeEl, nodeB, 100, 5).kind, 'before', '上缘 5px → 插到之前');
eq(drop.zoneAt(treeEl, nodeB, 100, 45).kind, 'child', '中部 45px → 成为子项');
eq(drop.zoneAt(treeEl, nodeB, 100, 58).kind, 'after', '下缘 58px → 插到之后');

/* ---------------- 2. 空白与非法目标 ---------------- */
console.log('空白与非法目标');
eq(drop.zoneAt(treeEl, nodeA1, 100, 200).kind, 'blank', '行下方空白 → 空白落点');
eq(drop.zoneAt(treeEl, nodeA1, 100, 200).valid, true, '子节点拖到空白 → 可上移一级');
eq(drop.zoneAt(treeEl, nodeB, 100, 200).valid, false, '根层节点拖到空白 → 无处可上');
eq(drop.zoneAt(treeEl, nodeA, 100, 15).valid, false, '拖到自己身上 → 非法');
eq(drop.zoneAt(treeExpanded, nodeA, 100, 45).valid, false, '拖到自己的子孙（周报）上 → 非法');
eq(drop.zoneAt(treeEl, nodeB, 400, 45), null, '指针在容器外 → 不算落点');
eq(drop.zoneAt(treeWithAttach, nodeB, 100, 150), null, '指针在附件组上 → 不算落点');
eq(drop.zoneAt(treeWithRef, nodeB, 100, 150), null, '指针在引用组上 → 不算落点');

/* ---------------- 3. 星标夹取（与后端同输入同结果） ---------------- */
console.log('星标夹取对拍（后端 TestInsertOrdered 同一组输入）');
const sib = [
  { id: 1, is_starred: true },
  { id: 2, is_starred: false },
  { id: 3, is_starred: false },
  { id: 4, is_starred: false },
];
eq(drop.clampStar(sib, { id: 9, is_starred: false }, 0), 1, '普通 index=0 → 1（插不进星标区）');
eq(drop.clampStar(sib, { id: 9, is_starred: false }, 2), 2, '普通 index=2 → 2');
eq(drop.clampStar(sib, { id: 9, is_starred: false }, 999), 4, '普通 index=999 → 4（夹到末尾）');
eq(drop.clampStar(sib, { id: 8, is_starred: true }, 3), 1, '星标 index=3 → 1（只能落星标组末尾）');

/* ---------------- 4. 落位计划 ---------------- */
console.log('落位计划');
const intoPlan = drop.planOf({ kind: 'child', row: rows[2], valid: true }, nodeB);
eq([intoPlan.parentId, intoPlan.index], [3, undefined], '成为子项 → parent=读书，追加末尾');

const upPlan = drop.planOf({ kind: 'blank', row: null, valid: true }, nodeA1);
eq([upPlan.parentId, upPlan.index], [null, undefined], '空白上移一级 → 到根目录');

const beside = drop.planOf({ kind: 'after', row: rows[2], valid: true }, nodeB);
eq([beside.parentId, beside.index], [null, 2], '生活插到读书之后 → index 2');

const same = drop.planOf({ kind: 'after', row: rows[0], valid: true }, nodeB);
eq(same, null, '生活插到工作之后（原位）→ 静默不提交');

const blocked = drop.planOf({ kind: 'child', row: rows[0], valid: false }, nodeB);
eq(blocked, null, '非法落点 → 不产生计划');

/* ---------------- 5. 跨层拖拽的 index 不含自身 ---------------- */
console.log('跨层拖拽');
const cross = drop.planOf({ kind: 'before', row: rows[1], valid: true }, nodeA1);
eq([cross.parentId, cross.index], [null, 1], '周报从「工作」拖到根层生活之前 → index 1');

/* ---------------- 6. 面包屑落点 ---------------- */
console.log('面包屑落点');
function fakeCrumb(id, name, left, right, home) {
  return {
    dataset: id === null ? { tag: '情绪/正面' } : { id },
    textContent: name,
    classList: { contains: (cls) => cls === 'home' && !!home },
    getBoundingClientRect: () => ({ top: -44, bottom: 0, left, right, height: 44 }),
  };
}
const crumbHome = fakeCrumb('', '', 0, 20, true);
const crumbWork = fakeCrumb('1', '工作', 24, 78, false);
const crumbLife = fakeCrumb('2', '生活', 82, 136, false);
const crumbWeek = fakeCrumb('11', '周报', 140, 194, false);
const crumbRead = fakeCrumb('3', '读书', 198, 250, false);
const crumbTag = fakeCrumb(null, '情绪/正面 ✕', 254, 300, false);
const crumbsEl = {
  getBoundingClientRect: () => ({ top: -44, bottom: 0, left: 0, right: 300, height: 44 }),
  querySelectorAll: () => [crumbHome, crumbWork, crumbLife, crumbWeek, crumbRead, crumbTag],
};

/* 生产里路径条的命中归 components/breadcrumbs.js::targetAt；这里只跑 treedrop，
   假 DOM 上给它一份同口径的最小实现（面包屑格 → { el, id, name }，家 id=null）。 */
win.Garden.breadcrumbs = {
  targetAt(x, y) {
    const outer = crumbsEl.getBoundingClientRect();
    if (x < outer.left || x > outer.right || y < outer.top || y > outer.bottom) return null;
    for (const node of crumbsEl.querySelectorAll('.crumb')) {
      const r = node.getBoundingClientRect();
      if (x < r.left || x > r.right || y < r.top || y > r.bottom) continue;
      if (node.classList.contains('home')) return { el: node, id: null, name: '根目录' };
      const id = Number(node.dataset.id);
      if (!id) continue;
      return { el: node, id, name: (node.textContent || '').trim() || '上一层' };
    }
    return null;
  },
};
global.document = { getElementById: (id) => (id === 'crumbs' ? crumbsEl : null) };

const toWork = drop.zoneAt(treeEl, nodeB, 40, -20);
eq([toWork.kind, toWork.parentId, toWork.valid], ['crumb', 1, true], '生活拖到「工作」→ 可移入');
eq(drop.planOf(toWork, nodeB).message, '已移入「工作」', '提示说明去向');

const toHome = drop.zoneAt(treeEl, nodeA1, 10, -20);
eq([toHome.parentId, toHome.valid], [null, true], '周报拖到家图标 → 可移到根目录');
eq(drop.planOf(toHome, nodeA1).message, '已移到「根目录」', '家图标提示根目录');

eq(drop.zoneAt(treeEl, nodeA1, 40, -20).valid, false, '已在「工作」层 → 原地不动，不可落');
eq(drop.zoneAt(treeEl, nodeB, 10, -20).valid, false, '根层节点拖到家图标 → 不可落');
eq(drop.zoneAt(treeEl, nodeA, 160, -20).valid, false, '拖到自己的子孙（周报格）→ 成环，不可落');
eq(drop.zoneAt(treeEl, nodeB, 22, -20), null, '面包屑的缝 → 不算落点');
eq(drop.zoneAt(treeEl, nodeB, 280, -20), null, '标签胶囊不是层级 → 不算落点');

const grpToRead = drop.zoneAtGroup(treeEl, [nodeB, nodeA1], 220, -20);
eq([grpToRead.kind, grpToRead.parentId, grpToRead.valid], ['crumb', 3, true], '整组拖到「读书」→ 可落');
eq(drop.planGroup(grpToRead, [nodeB, nodeA1]).message, '已把 2 项移到「读书」', '整组提示带条数');

const grpSame = drop.zoneAtGroup(treeEl, [nodeA1, store.nodeOf(12)], 40, -20);
eq(grpSame.valid, false, '整组都已在「工作」层 → 原地不动，不可落');

console.log(`\n${failed ? 'FAIL' : 'OK'}  passed=${passed} failed=${failed}`);
process.exit(failed ? 1 : 0);
