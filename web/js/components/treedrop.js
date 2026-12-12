window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 拖拽的两件「算账」：指针落在哪个区域（命中判定），以及落位后该调什么（落位计划）。
// 不碰事件、不碰视觉，只读 store 与 DOM 的矩形。
// 星标夹取与后端 core/tree.py::insert_ordered 同一套口径——插入线画在哪，就得落在哪。
//
// index 语义：新父级显示顺序里的第几位（0 基，**不含被拖节点自身**）。
// undefined = 不传，由后端追加末尾（「成为子项」和「上移一级」都走这条）。

const store = G.store;

const MID_MIN = 8;         // 「成为子项」区最薄 8px，行再矮也点得中
const MID_RATE = 0.4;      // 三区：上下各 30%，中间 40%

/* ---------------- 命中判定 ---------------- */
/* 指针在容器的哪一块：{ kind: 'child'|'before'|'after'|'blank'|'crumb', row, valid }；null = 不算落点 */
function zoneAt(treeEl, node, x, y) {
  const crumb = crumbTarget(x, y);
  if (crumb) return crumbZone(crumb, [node]);
  return treeZone(treeEl, node, x, y);
}

function treeZone(treeEl, node, x, y) {
  if (!treeEl) return null;
  const box = treeEl.getBoundingClientRect();
  if (x < box.left || x > box.right || y < box.top || y > box.bottom) return null;
  if (hitAttachment(treeEl, y)) return null;            // 附件 / 引用组不是落点，别误伤
  const row = rowAt(treeEl, y);
  if (!row) return { kind: 'blank', row: null, valid: canMoveUp(node) };
  const ok = besideOk(row, node);
  const rect = row.getBoundingClientRect();
  const midH = Math.max(rect.height * MID_RATE, MID_MIN);
  const rel = y - rect.top;
  if (rel < (rect.height - midH) / 2) return { kind: 'before', row, valid: ok };
  if (rel > (rect.height + midH) / 2) return { kind: 'after', row, valid: ok };
  return { kind: 'child', row, valid: ok };
}

/* 面包屑某一格：{ el, parentId, name }；null = 不是层级（标签筛选的胶囊 / 缝里）。
   家图标 id 是 null，代表根目录；节点可以挂根，所以这里算合法目标。
   层级太深时中段收进 … 浮层，命中口径交给 breadcrumbs.targetAt（面板行同样算落点）。 */
function crumbTarget(x, y) {
  if (!G.breadcrumbs || !G.breadcrumbs.targetAt) return null;
  const hit = G.breadcrumbs.targetAt(x, y);
  if (!hit) return null;
  return { el: hit.el, parentId: hit.id, name: hit.name };
}

/* 拖到面包屑 = 搬进那一层。树只画当前层，往上搬在树里没有行可落，路径条是唯一出口。
   已经在目标层 = 原地不动；目标是自己或自己的子孙 = 成环，都按不可落处理。 */
function crumbZone(crumb, nodes) {
  const parentId = crumb.parentId;
  const banned = parentId !== null
    && nodes.some((node) => parentId === node.id || isDescendant(parentId, node.id));
  const same = nodes.every((node) => store.get().parentOf.get(node.id) === parentId);
  return { kind: 'crumb', row: crumb.el, parentId, name: crumb.name, valid: !banned && !same };
}

function hitAttachment(treeEl, y) {
  for (const group of treeEl.querySelectorAll('.att-group, .ref-group')) {
    const rect = group.getBoundingClientRect();
    if (y >= rect.top && y <= rect.bottom) return true;
  }
  return false;
}

/* 附件行与引用行也是 .node，必须排掉：它们不是树节点，不能被当成落点。
   附件拖拽（attachdrag.js）也用它命中目标行，所以一并导出成 rowAtY。 */
function rowAt(treeEl, y) {
  for (const row of treeEl.querySelectorAll('.node:not(.att-inline-row):not(.ref-inline-row)')) {
    if (row.offsetParent === null) continue;            // 被过滤词隐藏的行不算落点
    const rect = row.getBoundingClientRect();
    if (y >= rect.top && y <= rect.bottom) return row;
  }
  return null;
}

/* 拖到自身或自己的子孙上一律不许（后端 CYCLE_DETECTED 也是这条） */
function besideOk(row, node) {
  const id = Number(row.dataset.id);
  return id !== node.id && !isDescendant(id, node.id);
}

/* 拖到空白 = 上移一级；已经在根层就无处可上 */
function canMoveUp(node) {
  const parent = store.get().parentOf.get(node.id);
  return parent !== undefined && parent !== null;
}

function isDescendant(id, ancestorId) {
  let cur = store.get().parentOf.get(id);
  let guard = 0;
  while (cur !== undefined && cur !== null && guard < 500) {
    if (cur === ancestorId) return true;
    cur = store.get().parentOf.get(cur);
    guard += 1;
  }
  return false;
}

/* ---------------- 落位计划 ---------------- */
/* zone: zoneAt 的返回值 → { parentId, index, message } | null（不可落 / 原位） */
function planOf(zone, node) {
  if (!zone || !zone.valid) return null;
  if (zone.kind === 'blank') return planUp(node);
  if (zone.kind === 'crumb') return planCrumb(zone);
  const targetId = Number(zone.row.dataset.id);
  if (zone.kind === 'child') return planInto(zone, node, targetId);
  if (zone.kind === 'before' || zone.kind === 'after') return planBeside(zone, node, targetId);
  return null;
}

/* 成为子项：追加到目标末尾（现有 nodes_move 不传 index 的行为） */
function planInto(zone, node, targetId) {
  if (targetId === node.id) return null;
  return {
    parentId: targetId,
    index: undefined,
    message: `已移入「${zone.row.dataset.name || '目标'}」`,
  };
}

/* 落到面包屑：搬进那一层，index 不传 = 追加末尾（与「成为子项」同一口径） */
function planCrumb(zone) {
  return {
    parentId: zone.parentId,
    index: undefined,
    message: zone.parentId === null ? '已移到「根目录」' : `已移入「${zone.name}」`,
  };
}

/* 整组落到面包屑：已经在目标层的成员不算搬，只按真正要动的条数报数 */
function planCrumbGroup(zone, nodes) {
  const movers = nodes.filter((node) => store.get().parentOf.get(node.id) !== zone.parentId);
  if (!movers.length) return null;
  if (movers.length === 1) return planCrumb(zone);
  const where = zone.parentId === null ? '根目录' : `「${zone.name}」`;
  return { parentId: zone.parentId, index: undefined, message: `已把 ${movers.length} 项移到${where}` };
}

/* 拖到空白：上移一级 —— 移到「被拖节点自己父级的父级」下。
   注意不是当前文件夹的父级：就地展开时被拖行可能来自更深的一层。 */
function planUp(node) {
  const parent = store.get().parentOf.get(node.id);
  if (parent === undefined || parent === null) return null;      // 已在根层，无处可上
  const up = store.get().parentOf.get(parent);
  const target = up === undefined || up === null ? null : up;
  return {
    parentId: target,
    index: undefined,
    message: `已移到「${target === null ? '根目录' : nameOf(target)}」`,
  };
}

/* 插到某行之前/之后：与目标同级，位置按显示序列算 */
function planBeside(zone, node, targetId) {
  const parentId = store.get().parentOf.get(targetId);
  const siblings = siblingsOf(parentId);
  const selfAt = siblings.findIndex((each) => each.id === node.id);
  const targetAt = siblings.findIndex((each) => each.id === targetId);
  if (targetAt < 0) return null;
  let idx = targetAt + (zone.kind === 'after' ? 1 : 0);
  if (selfAt >= 0 && selfAt < idx) idx -= 1;          // 自己会被摘掉，后面的下标要退一格
  const pos = clampStar(siblings, node, idx);
  if (selfAt >= 0 && pos === selfAt) return null;      // 原位：静默，不弹 toast
  return {
    parentId: parentId === undefined ? null : parentId,
    index: pos,
    message: `已插到「${zone.row.dataset.name || '那一行'}」${zone.kind === 'before' ? '之前' : '之后'}`,
  };
}

/* 星标置顶是 sort_key 的第一档，插入点只能落在自己那个星标组的区间里。
   与后端 _star_bounds 同一套：星标组在 [0, 星标数]，普通组在 [星标数, 总数]。 */
function clampStar(siblings, moving, idx) {
  const rest = siblings.filter((each) => each.id !== moving.id);
  const stars = rest.filter((each) => each.is_starred).length;
  const lo = moving.is_starred ? 0 : stars;
  const hi = moving.is_starred ? stars : rest.length;
  return Math.min(Math.max(idx, lo), hi);
}

function siblingsOf(parentId) {
  return store.kidsOfFolder(parentId === undefined ? null : parentId);
}

function nameOf(id) {
  const node = store.nodeOf(id);
  return node && node.name ? node.name : '上级';
}

/* ---------------- 多选：整组落位 ---------------- */
/* 单条那几条函数保持原样不动（上一期的 29 条断言全压在它们身上），整组走下面这一套。
   差别只有三处：禁落要按整组的并集算、插位要扣掉「被拖成员自己占的格子」、
   星标夹取要取整组可行区间的交集。 */

/* 整组拖拽：先用首成员拿命中，再按整组重判能不能落 */
function zoneAtGroup(treeEl, nodes, x, y) {
  if (!nodes || !nodes.length) return null;
  const crumb = crumbTarget(x, y);
  if (crumb) return crumbZone(crumb, nodes);
  const zone = treeZone(treeEl, nodes[0], x, y);
  if (!zone) return null;
  if (zone.kind === 'blank') return { kind: 'blank', row: null, valid: canMoveUp(nodes[0]) };
  const id = Number(zone.row.dataset.id);
  return { kind: zone.kind, row: zone.row, valid: !bannedIn(nodes, id) };
}

/* 落在任一成员自己或它的子孙上 = 成环，直接禁 */
function bannedIn(nodes, id) {
  return nodes.some((node) => id === node.id || isDescendant(id, node.id));
}

function planGroup(zone, nodes) {
  if (!zone || !zone.valid || !nodes || !nodes.length) return null;
  const n = nodes.length;
  if (zone.kind === 'crumb') return planCrumbGroup(zone, nodes);
  if (zone.kind === 'blank') {
    const plan = planUp(nodes[0]);                 // 整组按首成员的父级上移一级
    if (!plan) return null;
    if (n === 1) return plan;
    return { ...plan, message: `已把 ${n} 项移到${plan.parentId === null ? '根目录' : `「${nameOf(plan.parentId)}」`}` };
  }
  const targetId = Number(zone.row.dataset.id);
  const name = zone.row.dataset.name || '目标';
  if (zone.kind === 'child') {
    return {
      parentId: targetId,
      index: undefined,
      message: n > 1 ? `已把 ${n} 项移入「${name}」` : `已移入「${name}」`,
    };
  }
  return planBesideGroup(zone, nodes, targetId);
}

/* 插到某行之前/之后：先算显示序列里的位置，再扣掉排在前面的被拖成员占的格子 */
function planBesideGroup(zone, nodes, targetId) {
  const parentId = store.get().parentOf.get(targetId);
  const siblings = siblingsOf(parentId);
  const ids = new Set(nodes.map((node) => node.id));
  const targetAt = siblings.findIndex((each) => each.id === targetId);
  if (targetAt < 0) return null;
  let idx = targetAt + (zone.kind === 'after' ? 1 : 0);
  idx -= siblings.slice(0, Math.max(idx, 0)).filter((each) => ids.has(each.id)).length;
  const name = zone.row.dataset.name || '那一行';
  return {
    parentId: parentId === undefined ? null : parentId,
    index: clampStars(siblings, nodes, idx),
    message: nodes.length > 1
      ? `已把 ${nodes.length} 项插到「${name}」${zone.kind === 'before' ? '之前' : '之后'}`
      : `已插到「${name}」${zone.kind === 'before' ? '之前' : '之后'}`,
  };
}

/* 星标夹取（整组）：取每个成员可行区间的交集；混选时交不出来，就按首成员那一档，
   与后端「逐个 insert_ordered」的实际结果一致——插入线可能不是最终落点，这一情形
   在方案阶段已确认接受（不改排序规则的代价）。 */
function clampStars(siblings, nodes, idx) {
  const ids = new Set(nodes.map((node) => node.id));
  const rest = siblings.filter((each) => !ids.has(each.id));
  const stars = rest.filter((each) => each.is_starred).length;
  const los = nodes.map((node) => (node.is_starred ? 0 : stars));
  const his = nodes.map((node) => (node.is_starred ? stars : rest.length));
  const lo = Math.max(...los);
  const hi = Math.min(...his);
  if (lo <= hi) return Math.min(Math.max(idx, lo), hi);
  return Math.min(Math.max(idx, los[0]), his[0]);
}

G.treedrop = {
  zoneAt, planOf, clampStar, rowAtY: rowAt,
  zoneAtGroup, planGroup, clampStars,
};
})(window.Garden);
