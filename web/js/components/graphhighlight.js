window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱高亮状态：命中一跳邻居、点亮圈内连线、压暗其余元素，并重贴全名标签。
// 从 graphrender.js 拆出（那边顶着 400 行 FAIL 线；高亮只读 at 句柄，不碰视图生命周期）。

let litRoots = [];         // 当前高亮的根（聚焦视图要读「选中了谁」）

/* 高亮变化后重贴标签：命中 / 邻居给全名，其余回短名 */
function relabel(at) {
  if (!at) return;
  at.label.text(function (d) { return G.graphdraw.labelText(d, this); });
}

/* 单击高亮一跳邻居：白名单 = 命中项（可多个）+ 它们的一跳邻居，其余 dim */
function highlight(at, target) {
  if (!at) return;
  const roots = (Array.isArray(target) ? target : [target]).map((one) => String(one));
  litRoots = roots.slice();
  const near = new Set(roots);
  for (const one of at.links) {
    const src = String(one.source);
    const dst = String(one.target);
    if (roots.includes(src)) near.add(dst);
    if (roots.includes(dst)) near.add(src);
  }
  const inside = (each) => near.has(String(each));
  at.node.classed('hit', (d) => roots.includes(String(d.id)))
    .classed('near', (d) => inside(d.id) && !roots.includes(String(d.id)))
    .classed('dim', (d) => !inside(d.id));
  at.label.classed('dim', (d) => !inside(d.id))
    .classed('near', (d) => inside(d.id))
    .classed('hit', (d) => roots.includes(String(d.id)));   // 命中项标签强制显示（缩小时也不许藏）
  // forceLink 已经把绘制用的 source/target 换成节点对象，两端都得转回 id 再比
  const linkId = (one) => (one && typeof one === 'object' ? one.id : one);
  const ends = (l) => [linkId(l.source), linkId(l.target)];
  // 命中圈内（命中项 + 一跳邻居）之间的线全亮；直接连着命中项的记 .spoke 再亮一档（见 graph-edge.css）
  const linked = (l) => ends(l).every(inside);
  const incident = (l) => ends(l).some((id) => roots.includes(String(id)));
  at.link.classed('dim', (l) => !linked(l)).classed('lit', linked).classed('spoke', incident);
  // 徽标跟着一起压暗：不然一圈亮点浮在灰掉的图上，看着像另一层 UI
  if (at.badge) at.badge.classed('dim', (d) => !inside(d.id));
  relabel(at);
}

function clearHighlight(at) {
  if (!at) return;
  litRoots = [];
  at.node.classed('hit', false).classed('near', false).classed('dim', false);
  at.label.classed('dim', false).classed('hit', false).classed('near', false);
  at.link.classed('dim', false).classed('lit', false).classed('spoke', false);
  if (at.badge) at.badge.classed('dim', false);
  relabel(at);
}

function lit() {
  return litRoots.slice();
}

G.graphhighlight = { highlight, clearHighlight, relabel, lit };
})(window.Garden);