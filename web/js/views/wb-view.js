/* 白板视图层：缩放 / 重置 / 适应全部 + 右侧竖条。只动 state.view，不碰节点数据。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const MIN_K = 0.35, MAX_K = 2.2, PAD = 120;
let ctx = null;

function init(c) { ctx = c; }

function stageSize() {
  const box = ctx.dom.stage.getBoundingClientRect();
  return { w: box.width, h: box.height };
}

/* 以 stage 内某点（默认正中）为锚缩放：锚点下面的世界坐标一动不动。
   滚轮那条链路自己算过一遍同样的公式（要拿鼠标位置），这里是按钮与重置用的版本。 */
function zoomAt(k, px, py) {
  const v = ctx.state.view;
  const nk = Math.max(MIN_K, Math.min(MAX_K, k));
  if (Math.abs(nk - v.k) < 1e-4) return;
  const size = stageSize();
  const ax = px === undefined ? size.w / 2 : px;
  const ay = py === undefined ? size.h / 2 : py;
  const wx = (ax - v.x) / v.k, wy = (ay - v.y) / v.k;
  v.x = ax - wx * nk;
  v.y = ay - wy * nk;
  v.k = nk;
  ctx.applyView(v);
}

function zoomIn() { zoomAt(ctx.state.view.k * 1.2); }
function zoomOut() { zoomAt(ctx.state.view.k / 1.2); }
function resetZoom() { zoomAt(1); }   // 只回 100%，不重新布局

/* 适应全部：空板退回原点居中（否则会算出 -Infinity）。
   extra 可传幽灵预览卡（含 x/y/w/h），让「板面 + 待确认的预览」一起进视口。 */
function fit(extra) {
  const nodes = extra && extra.length ? ctx.state.nodes.concat(extra) : ctx.state.nodes;
  const size = stageSize();
  if (!nodes.length) {
    ctx.state.view = { x: size.w / 2, y: size.h / 2, k: 1 };
    return ctx.applyView(ctx.state.view);
  }
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const n of nodes) {
    if (n.x < minX) minX = n.x;
    if (n.y < minY) minY = n.y;
    if (n.x + n.w > maxX) maxX = n.x + n.w;
    if (n.y + n.h > maxY) maxY = n.y + n.h;
  }
  const k = Math.max(MIN_K, Math.min(1.2, Math.min(
    size.w / (maxX - minX + PAD), size.h / (maxY - minY + PAD))));
  ctx.state.view = {
    x: (size.w - (maxX - minX) * k) / 2 - minX * k,
    y: (size.h - (maxY - minY) * k) / 2 - minY * k, k };
  ctx.applyView(ctx.state.view);
}

/* 右侧竖条：上组是视图（放大 / 重置 / 适应 / 缩小），下组是历史（撤销 / 重做）。
   图标走 G.icons.fill —— 它图标没变就一个字节都不写，按钮子节点不会在
   「按下→松开」之间被重写（被重写就会算不出共同祖先，click 不派发）。 */
const RAIL = [
  [{ act: 'zoom-in', icon: 'plus', title: '放大' },
    { act: 'reset-zoom', icon: 'refresh', title: '重置视图（100%）' },
    { act: 'fit', icon: 'fit', title: '缩放到全部' },
    { act: 'zoom-out', icon: 'minus', title: '缩小' }],
  [{ act: 'undo', icon: 'undo', title: '撤销（Ctrl+Z）' },
    { act: 'redo', icon: 'redo', title: '重做（Ctrl+Shift+Z）' }],
];

function run(act) {
  if (act === 'zoom-in') return zoomIn();
  if (act === 'zoom-out') return zoomOut();
  if (act === 'reset-zoom') return resetZoom();
  if (act === 'fit') return fit();
  if (act === 'undo' || act === 'redo') return B.actions.run(act);
}

function rail(container) {
  const bar = document.createElement('div');
  bar.className = 'wb-rail';
  for (const group of RAIL) {
    const g = document.createElement('div');
    g.className = 'wb-rail-group';
    for (const it of group) {
      const btn = document.createElement('button');
      btn.dataset.act = it.act;
      btn.title = it.title;
      G.icons.fill(btn, it.icon, 16);
      // 双击派发两次 click（detail 1 / 2）：不去重会连跳两级缩放、连退两步
      btn.addEventListener('click', (ev) => { if (ev.detail > 1) return; run(it.act); });
      g.appendChild(btn);
    }
    bar.appendChild(g);
  }
  container.appendChild(bar);
  return bar;
}

function setOff(btn, off) {
  if (btn && btn.disabled !== off) btn.disabled = off;
}

/* 撤销/重做随栈深变灰；只读态两个都灰（run 里也只读拦截）。
   只在真的变了才写 disabled —— rebuild 会被水合反复触发。 */
function syncRail() {
  const bar = ctx && ctx.dom && ctx.dom.rail;
  if (!bar) return;
  const ro = !!ctx.state.readonly;
  setOff(bar.querySelector('[data-act=undo]'), ro || !B.actions.canUndo());
  setOff(bar.querySelector('[data-act=redo]'), ro || !B.actions.canRedo());
}

B.view = { init, zoomAt, zoomIn, zoomOut, resetZoom, fit, rail, run, syncRail };
})(window.Garden);
