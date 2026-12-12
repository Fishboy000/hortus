window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 换图衔接（2026-12-04 用户：「从只看这一圈退回到正常视图…直接变空白重新刷新节点，太突兀」）。
   graphrender.render 每次换一整套节点都会删掉旧 svg 重建，中间没有任何过渡：用户看到的是
   当前这张图忽然消失、另一张已经摆好的图直接出现。这里只做一件事——旧图留在最上层原地淡出，
   新图从三成透明度一起淡入，于是视觉上是「旧图化开、新图显出来」，不会先白一下再蹦出一屏节点。
   只管 DOM 层的这一次交接，不碰布局、不碰缩放：坐标与适配仍归 graphrender。
   clear() 代替原来那句 selectAll('svg').remove()：换图时顺手把旧图摘下来交给 fade()。 */

const SWAP_MS = 220;       // 与 graph.css 里 .gv-swap-out 的 transition 对齐

/* animate=true 才留旧图（进/出聚焦、切星标、改层级）；增量重绘（展开徽标）是同图加减小件，不要淡 */
function clear(canvas, animate) {
  const old = animate ? canvas.querySelector('svg') : null;
  for (const svg of canvas.querySelectorAll('svg')) svg.remove();
  return old;
}

/* 新图已画好：旧图挂回最上层退透明度，新图同时从 .30 提到 1（避免新图一上来就整张压着旧图）。
   两帧后再动，保证新图已经完成第一次绘制，否则第一帧仍是底色。
   旧图 pointer-events:none（见 graph.css），淡出这 220ms 里点击落到新图上，不挡操作。 */
function fade(canvas, old, next, at) {
  if (old) {
    old.classList.add('gv-swap-out');
    canvas.appendChild(old);
  }
  if (!old && !next) return at;               // 首开没旧图 / 增量重绘：不动画
  if (next) next.classList.add('gv-swap-in');
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (old) old.classList.add('gv-swap-fade');
    if (next) next.classList.add('gv-swap-on');
    window.setTimeout(() => {
      if (old) old.remove();
      if (next) next.classList.remove('gv-swap-in', 'gv-swap-on');
    }, SWAP_MS + 60);
  }));
  return at;
}

G.graphswap = { clear, fade };
})(window.Garden);
