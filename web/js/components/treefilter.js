window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 层级过滤（导航树搜索框）：判命中、补祖先、决定哪几层要展开。只改「显示」与「展开集合」，
// 不碰数据。从 components/sidebar.js 拆出来：那边压在 400 行红线上，而「哪些行该显示、哪些
// 层该展开」是独立职责，与「一行怎么画」无关。

const store = G.store;

/* 层级内过滤：只隐藏行，不改数据（demo 的 filter 行为）。
   两件事必须一起做，少一件显示出来就是错的：
   ① 命中行的祖先行要留着——只按名字逐行 display:none 的话，命中的子行会挂在被
      藏掉的父行下面，缩进上是一根没有枝干的孤儿；
   ② 折叠层里的命中先由 expandToMatches 把祖先链展开，这里只负责「已经画出来的行」，
      光靠它搜不到收起着的那几层。 */
function filterRows(treeEl, keyword) {
  const q = normQuery(keyword);
  // 附件 / 引用组收起时只露 5 行；有过滤词就全露，否则匹配项藏在第 6 行以后会搜不到
  treeEl.querySelectorAll('.att-rows, .ref-rows').forEach((rows) => rows.classList.toggle('has-q', !!q));
  const rows = treeEl.querySelectorAll('.node');
  if (!q) {
    rows.forEach((row) => { row.style.display = ''; });
    return;
  }
  const keep = new Set();
  rows.forEach((row) => { if (normQuery(row.dataset.name).includes(q)) keep.add(row); });
  // 先拍快照再向上补祖先：Set 迭代会连新加进来的一起走，直接在 keep 上循环会反复上溯
  for (const row of [...keep]) keepAncestors(row, keep);
  rows.forEach((row) => { row.style.display = keep.has(row) ? '' : 'none'; });
}

function normQuery(value) {
  return String(value === undefined || value === null ? '' : value).trim().toLowerCase();
}

/* 一条命中行的祖先行全收进 keep：父行在，子行才有枝干可挂 */
function keepAncestors(row, keep) {
  let box = row.closest('.inline-children');
  while (box) {
    const wrap = box.parentNode;                    // .node-wrap：父行与子层共用这一个壳
    const parent = wrap && wrap.firstElementChild;
    if (!parent || !parent.classList.contains('node')) return;
    keep.add(parent);
    box = parent.closest('.inline-children');
  }
}

/* ---------------- 过滤时的展开 ----------------
   过滤词命中折叠层里的节点时，那一层根本不在 DOM 里（renderNode 只画 expanded 里的
   子层），所以搜索得先把命中节点的祖先链补进展开集合。返回 true 表示集合变了、调用方
   要整树重画；没变就只走 filterRows 那条轻路径，别让每敲一个字都重建一次树。
   只记「本次过滤自动展开」的那一批：换关键词先撤上一轮的，用户手动展开的绝不碰；
   清空关键词时把这一批收回去，不让树越搜越全展开。
   展开集合住在 sidebar（它才是「哪层开着」的所有者），这里只经 expandId / unexpandId
   这两个窄口子动它，别把状态所有权摊成两份。 */
let autoExpanded = new Set();

function expandToMatches(keyword) {
  const prev = autoExpanded;                    // 上一轮自动展开的那批
  autoExpanded = new Set();
  for (const id of prev) G.sidebar.unexpandId(id);   // 先撤回，整套按新关键词重算
  const q = normQuery(keyword);
  const state = store.get();
  // 标签结果是跨层的平铺清单、白板层本来就没子项：这两种模式下没有折叠层可展开
  if (q && !state.activeTags.length && !state.wbLevel) {
    for (const node of store.kidsOfFolder(state.currentId)) walkMatches(node, [], q);
  }
  /* 比「前后两版自动展开集合」而不是比 expanded.size：先撤后加会让 size 抵消，
     那样同一关键词第二次也报「变了」，敲字路径就会每次整树重画。 */
  if (prev.size !== autoExpanded.size) return true;
  for (const id of autoExpanded) if (!prev.has(id)) return true;
  return false;
}

/* ancestors 只带祖先、不含命中节点自己：命中行留在原地即可，它的子层没被搜过、
   不该跟着铺开（否则一次搜索能把整棵子树全展开）。 */
function walkMatches(node, ancestors, q) {
  if (normQuery(node.name).includes(q)) {
    for (const id of ancestors) {
      if (G.sidebar.expandId(id)) autoExpanded.add(id);   // 父行本来就开着：不算自动展开
    }
    return;                                     // 这层已经露出来了，往下不必再找
  }
  for (const kid of node.children || []) walkMatches(kid, ancestors.concat(node.id), q);
}

/* 切层级 / 整树重置时清掉「自动展开」的记账（expanded 本身由 sidebar 清） */
function forget() { autoExpanded = new Set(); }

G.treefilter = { filterRows, expandToMatches, forget };
})(window.Garden);
