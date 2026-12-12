window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 图谱左下那行计数文字（2026-12-03 从 views/graph.js 拆出）。
   它只做一件事：把「画了多少 / 一共多少 / 几条边 / 展开过几处 /
   现在开没开只看这一圈」拼成一句话写进 #gvCount。数字现取不缓存——拆出来是为了让
   views/graph.js 留在 400 行以内，不是再造一层数据。
   密集模式原先在这行末尾补「点击节点看全部连线」，2026-12-09 按用户要求删掉；
   该提示仍留在图例面板里（graphpanel::legend）。 */

let hooks = null;                     // { box }
let last = { vis: 0, edges: 0, total: 0 };

function init(opts) {
  hooks = opts || null;
  return !!hooks;
}

function countLine(vis, edges, total) {
  let line = `画布 ${vis} / 全图 ${total} · 边 ${edges}`;
  if (G.graphfocus.on()) {
    line += G.graphexpand.focus() != null
      ? ' · 只看这一圈中：Esc 或「返回全图」回全图'
      : ' · 只看这一圈已开启：单击节点只看它这一圈';
  }
  const k = G.graphexpand.count();
  if (k) line += ` · 已展开 ${k} 处`;
  return line;
}

/* 画完一次就报一次：计数跟着可见集与边数走，顺便把这三个数记住给 reset 用 */
function count(vis, edges, total) {
  if (!hooks) return;
  last = { vis, edges, total };
  hooks.box.textContent = countLine(vis, edges, total);
}

/* 高亮被清掉（点空白、Esc 收面板）时把「节点 N / 边 M」还回去 */
function reset() {
  if (!hooks) return;
  hooks.box.textContent = countLine(last.vis, last.edges, last.total);
}

/* 搜索列表来了就换成命中提示；列表收起后由 reset() 还回去 */
function hits(items) {
  if (!hooks) return;
  if (!items.length) { hooks.box.textContent = '没有匹配的节点'; return; }
  const names = items.slice(0, 3).map((one) => one.label).join(' / ');
  hooks.box.textContent = `命中 ${items.length} 个：${names}`;
}

G.graphhud = { init, count, reset, hits };
})(window.Garden);
