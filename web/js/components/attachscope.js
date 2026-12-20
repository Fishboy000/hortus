window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件页的「看什么」与「谁不用再取一次」：层级范围判定 + 列表缓存。
// 两件事都是纯状态，和怎么画一行无关，所以从 views/attachments.js 里分出来
// （那边要守着 300 行红线，也不该同时操心渲染和缓存）。

const store = G.store;
const CACHE_MAX = 16;                  // 只压最近几屏：同一层级反复打开不必重拉

let pinnedAll = false;                 // 本栏里手点了「全部附件」：临时覆盖层级，重进视图失效
let pinnedScope;                       // 从「前往所属节点」跳回时还原的现场范围：undefined=未钉，null=全库，节点 id=钉在该层
const cache = new Map();

/* 选中了节点就按那个节点，否则按左栏树停的那一层；都没有 = 根 = 全库。
   先 selectedId：用户刚点的是「这一篇」，它比「我在哪个目录」更接近意图；
   纯导航（双击文件夹 / 面包屑）会把 selectedId 置空，这时才回落到 currentId。 */
function levelId() {
  const s = store.get();
  if (s.selectedId !== null && s.selectedId !== undefined) return s.selectedId;
  return s.currentId === undefined ? null : s.currentId;
}

function label(id) {
  if (id === null || id === undefined) return '全部附件';
  const node = store.nodeOf(id);
  return (node && node.name) || '当前层级';
}

/* 右键「移动到该节点下」的目标：先认这一栏正在看的节点（树内附件组 / 正文卡片 /
   层级附件视图各自传进来），全库视图没有上下文节点才退回左树当前选中 / 所在层。
   根层没有真实节点，附件挂不上去——返回 null 让菜单置灰，别等后端报「节点不存在」。
   short 是给菜单右侧灰字用的短名，长节点名不该把菜单撑宽。 */
function hereTarget(ctxNodeId) {
  const raw = ctxNodeId === null || ctxNodeId === undefined ? levelId() : ctxNodeId;
  if (raw === null || raw === undefined) return null;
  const node = store.nodeOf(raw) || store.nodeOf(Number(raw));   // 导航带过来的 id 可能是字符串
  if (!node) return null;
  const name = node.name || '当前层级';
  return { id: node.id, name, short: name.length > 12 ? `${name.slice(0, 11)}…` : name };
}

/* 显式钉住（正文「查看全部」）> 跳转返回的现场 > 手点「全部」> 层级。
   现场要持久钉住而不是只顶一次 render：跳转回来后左树仍选中目标节点（levelId 变了），
   之后任何一次 render / refresh 若回落到 levelId，列表就会悄悄换到目标节点的附件去。 */
function take(pinnedId) {
  if (pinnedId !== undefined) return pinnedId;
  if (pinnedScope !== undefined) return pinnedScope;
  return pinnedAll ? null : levelId();
}

function pinAll(value) {
  pinnedAll = value === true;
  pinnedScope = undefined;
}

function isPinnedAll() {
  return pinnedAll;
}

/* 钉住一个现场范围（null = 全部附件）；用户再点范围牌或重新 enter 都会清掉 */
function hold(id) {
  pinnedScope = id === undefined ? null : id;
  pinnedAll = pinnedScope === null;
}

/* 进入视图：上一次手点的「全部」不该留到下一次，否则从别的层级进来还是全库 */
function reset() {
  pinnedAll = false;
  pinnedScope = undefined;
}

function get(key) {
  return cache.get(key);
}

function put(key, items, counts) {
  cache.delete(key);                   // 重新插入排到末尾，淘汰时先扔最久没用的
  cache.set(key, { items, counts });
  while (cache.size > CACHE_MAX) cache.delete(cache.keys().next().value);
}

function clear() {
  cache.clear();
}

G.attachscope = { levelId, label, hereTarget, take, pinAll, isPinnedAll, hold, reset, get, put, clear };
})(window.Garden);
