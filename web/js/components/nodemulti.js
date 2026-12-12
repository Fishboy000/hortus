window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 左树多选：选中集只活在这里，**主选中仍由 store.selectedId 担任**——正文、标题、
// F2、☆ 按钮全都看它，一个字不改。多选只是「多出来的那些行」。
//
// 与 sidebar.js 的 expanded 一样属于视图态，不放 store：每按一次 Ctrl 就 notify 一次，
// 会让所有订阅者白重画一遍，而这里要改的只是几个 class。
//
// 归一化：集合里不留「祖先与后代同时在」的项。后端也会剪，但前端先剪才能保证
// 菜单上写「5 项」时真的动 5 个，而不是点下去只动 3 个。

const store = G.store;
const { toast } = G.ui;

const SEL = 'sel';

let ids = new Set();
let anchor = null;          // Shift 范围的起点
let host = null;            // 树容器，bind 时给

function bind(refs) {
  host = refs && refs.treeEl ? refs.treeEl : null;
}

/* ---------------- 读 ---------------- */
function has(id) { return ids.has(id); }
function size() { return ids.size; }
function list() { return [...ids]; }
function signature() { return [...ids].sort((a, b) => a - b).join(','); }
function nodes() { return [...ids].map((id) => store.nodeOf(id)).filter(Boolean); }

/* 拖拽要搬哪些：拖的是选中行就整组，拖的是别的行就只搬它自己 */
function dragSet(node) {
  if (!node) return [];
  return ids.has(node.id) && ids.size > 1 ? list() : [node.id];
}

/* ---------------- 改 ---------------- */
/* 普通点击：收窄到这一行。正文与 .active 由调用方的 view.select 负责 */
function only(id) {
  ids = new Set([id]);
  anchor = id;
  repaint();
}

function clear() {
  ids = new Set();
  anchor = null;
  repaint();
}

/* 点击分流：Shift 走范围，其余（Ctrl / ⌘）走增删。返回 false = 没加进去 */
function pick(node, event) {
  if (!node) return false;
  if (event && event.shiftKey) return extend(node.id);
  return toggle(node.id);
}

function toggle(id) {
  if (ids.has(id)) {
    ids.delete(id);
    if (anchor === id) anchor = ids.size ? list()[0] : null;
    repaint();
    return true;
  }
  if (!addable(id)) return false;
  ids.add(id);
  anchor = id;
  repaint();
  return true;
}

/* 能不能加：上级已在集合里就不加（子项会跟着上级一起动），下级反被上级替换 */
function addable(id) {
  for (const other of ids) {
    if (other !== id && isDescendant(id, other)) {
      toast('已选中它的上级，子项会跟着一起走');
      return false;
    }
  }
  for (const other of [...ids]) {
    if (isDescendant(other, id)) ids.delete(other);
  }
  return true;
}

/* Shift 范围：按**可见行顺序**（跨就地展开的层，不含附件行）。
   起点依次取 anchor → 主选中 → 本次点击。第三档必须存在：点过空白之后 anchor 与
   主选中都是空的，若起点继续落回空值，每次 Shift 都只选出这一行，
   「先按住 Shift 再点两行」就永远攒不成多选。 */
function extend(toId) {
  const order = visibleIds();
  const to = order.indexOf(toId);
  if (to < 0) return false;
  const base = anchor !== null ? anchor : store.get().selectedId;
  const at = base === null || base === undefined ? -1 : order.indexOf(base);
  const lo = Math.min(at < 0 ? to : at, to);
  const hi = Math.max(at < 0 ? to : at, to);
  anchor = at < 0 ? toId : base;    // 起点不在可见行里（被折叠/过滤）→ 以本次点击重新起头
  ids = new Set(order.slice(lo, hi + 1));
  prune();
  repaint();
  return true;
}

/* 去掉「祖先也在集合里」的项；范围选很容易一脚踩到父子俩 */
function prune() {
  if (ids.size < 2) return;
  const keep = new Set();
  for (const id of ids) {
    let covered = false;
    for (const other of ids) {
      if (other !== id && isDescendant(id, other)) {
        covered = true;
        break;
      }
    }
    if (!covered) keep.add(id);
  }
  if (keep.size !== ids.size) ids = keep;
}

/* Ctrl+A：当前可见的节点行全选（跨就地展开的层，不含附件行） */
function selectAll() {
  const order = visibleIds();
  if (!order.length) return 0;
  ids = new Set(order);
  anchor = order[0];
  const before = ids.size;
  prune();
  repaint();
  if (ids.size < before) toast('子项已含在父项里，没有重复计入');
  return ids.size;
}

/* 重拉树之后：已经不存在的 id 不能留在集合里，否则菜单会显示一个搬不动的数 */
function pruneMissing() {
  let changed = false;
  for (const id of [...ids]) {
    if (!store.nodeOf(id)) {
      ids.delete(id);
      changed = true;
    }
  }
  if (anchor !== null && !store.nodeOf(anchor)) anchor = null;
  if (changed) repaint();
}

/* ---------------- 画 ---------------- */
/* 什么算「要涂色」：2 项以上当然是多选；只有 1 项时还得看主选中在不在集合里——
   Ctrl/Shift 选出单项时不设主选中，那一行既没有 .sel 也没有 .active，
   不涂就等于「点了没反应」（点过空白、anchor 被清之后，Shift 首击必然是这个状态）。 */
function painting() {
  return ids.size > 1 || !ids.has(store.get().selectedId);
}

function mark(row, node) {
  if (node && painting() && ids.has(node.id)) row.classList.add(SEL);
}

function repaint() {
  const on = painting();
  for (const row of rows()) {
    row.classList.toggle(SEL, on && ids.has(Number(row.dataset.id)));
  }
}

/* ---------------- 行查询 ---------------- */
function rows() {
  if (!host) return [];
  return [...host.querySelectorAll('.node:not(.att-inline-row)')]
    .filter((row) => row.offsetParent !== null);
}

function visibleIds() {
  return rows().map((row) => Number(row.dataset.id));
}

/* childId 是不是 ancestorId 的后代（父级缺失或成环就停） */
function isDescendant(childId, ancestorId) {
  let cur = store.get().parentOf.get(childId);
  let guard = 0;
  while (cur !== undefined && cur !== null && guard < 500) {
    if (cur === ancestorId) return true;
    cur = store.get().parentOf.get(cur);
    guard += 1;
  }
  return false;
}

G.nodemulti = {
  bind, has, size, list, nodes, signature, dragSet,
  only, clear, pick, selectAll, prune, pruneMissing, mark, repaint, visibleIds,
};
})(window.Garden);
