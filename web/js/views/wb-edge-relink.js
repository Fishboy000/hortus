/* 白板已有连线的端点重连：选中连线两端显示手柄，拖某一端脱离并跟随鼠标，
   落到有效卡片锚点时提交（保留方向/文字/颜色，只改该端 from/to 与 side），
   落空 / 原地 / 另一端卡片都视为取消，原连线完全不变、不占撤销。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const NS = 'http://www.w3.org/2000/svg';
let dom = null;
let layer = null;
let drag = null;          // { id, end, origNode, origSide, otherNode, otherSide, target }

function nodeOf(state, id) { return state.nodes.find((n) => n.id === id) || null; }

function init(refs) {
  dom = refs;
  drag = null;
  layer = document.createElementNS(NS, 'svg');
  layer.setAttribute('class', 'wb-wires wb-edge-eps');
  dom.world.appendChild(layer);
}

function addHandle(edgeId, end, pt) {
  const g = document.createElementNS(NS, 'g');
  g.setAttribute('class', 'wb-edge-ep');
  g.dataset.end = end;
  g.dataset.id = edgeId;
  const hit = document.createElementNS(NS, 'circle');
  hit.setAttribute('class', 'wb-edge-ep-hit');
  hit.setAttribute('cx', pt.x); hit.setAttribute('cy', pt.y); hit.setAttribute('r', '16');
  const dot = document.createElementNS(NS, 'circle');
  dot.setAttribute('class', 'wb-edge-ep-dot');
  dot.setAttribute('cx', pt.x); dot.setAttribute('cy', pt.y); dot.setAttribute('r', '5.5');
  g.append(hit, dot);
  layer.appendChild(g);
}

/* 每次 syncAll 刷新选中连线的两个端点手柄；只读 / 没有选中 / 被预览覆盖时隐藏。 */
function sync(state) {
  if (!layer) return;
  layer.replaceChildren();
  if (!state || state.readonly || drag) return;
  const edge = state.selEdge ? state.edges.find((e) => e.id === state.selEdge) : null;
  if (!edge) return;
  const edgeEl = B.render && B.render.edgeEls && B.render.edgeEls.get(edge.id);
  if (edgeEl && edgeEl.g && edgeEl.g.classList.contains('wb-preview-src')) return;
  const a = nodeOf(state, edge.fromNode), b = nodeOf(state, edge.toNode);
  if (!a || !b) return;
  addHandle(edge.id, 'from', B.geo.anchor(a, edge.fromSide));
  addHandle(edge.id, 'to', B.geo.anchor(b, edge.toSide));
}

function toWorld(ev, state) {
  const box = dom.stage.getBoundingClientRect(), v = state.view;
  return { x: (ev.clientX - box.left - v.x) / v.k, y: (ev.clientY - box.top - v.y) / v.k };
}

function targetAt(pt, state, d) {
  const hit = B.geo.hitTest(state.nodes, pt, state.view.k);
  if (!hit) return null;
  const nu = hit.node;
  const side = hit.zone === 'port' || hit.zone === 'edge' ? hit.dir : B.geo.nearestSide(nu, pt);
  if (nu.id === d.otherNode) return null;                   // 不把端点连到自己的另一端形成自环
  if (nu.id === d.origNode && side === d.origSide) return null; // 拖回原位等于取消
  return { node: nu, side };
}

function start(ev, state) {
  if (!state || state.readonly || ev.button !== 0) return false;
  const handle = ev.target && ev.target.closest && ev.target.closest('.wb-edge-ep');
  if (!handle) return false;
  const edge = state.edges.find((e) => e.id === state.selEdge);
  if (!edge) return false;
  const isFrom = handle.dataset.end === 'from';
  const origNode = isFrom ? edge.fromNode : edge.toNode;
  const origSide = isFrom ? edge.fromSide : edge.toSide;
  const otherNode = isFrom ? edge.toNode : edge.fromNode;
  const otherSide = isFrom ? edge.toSide : edge.fromSide;
  if (!nodeOf(state, origNode) || !nodeOf(state, otherNode)) return false;
  drag = { id: edge.id, end: handle.dataset.end, origNode, origSide,
    otherNode, otherSide, target: null };
  const edgeEl = B.render.edgeEls.get(edge.id);
  if (edgeEl && edgeEl.g) edgeEl.g.classList.add('relinking');
  handle.style.opacity = '.35';
  return true;
}

function showPreview(ev, state) {
  const pt = toWorld(ev, state);
  const target = targetAt(pt, state, drag);
  drag.target = target;
  const fixed = nodeOf(state, drag.otherNode);
  if (!fixed) return;
  if (target) {
    // 预览按落板后连线方向（from→to）算，保证虚线 path 与提交后的真实连线逐点一致
    B.render.hover({ node: target.node, zone: 'port', dir: target.side });
    const isFrom = drag.end === 'from';
    const a = isFrom ? target.node : fixed, sa = isFrom ? target.side : drag.otherSide;
    const b = isFrom ? fixed : target.node, sb = isFrom ? drag.otherSide : target.side;
    const curve = B.route ? B.route.curve(a, sa, b, sb, state.nodes)
      : B.geo.bezier(a, sa, b, sb);
    B.render.previewPath(curve.d);
  } else {
    B.render.hover(null);
    const curve = B.route ? B.route.curveToPoint(fixed, drag.otherSide, pt, state.nodes) : null;
    if (curve && B.render.previewPath) B.render.previewPath(curve.d);
    else B.render.preview(fixed, drag.otherSide, pt);
  }
}

function move(ev, state) {
  if (!drag) return;
  showPreview(ev, state);
}

function cleanup() {
  if (!drag) return;
  const edgeEl = B.render.edgeEls.get(drag.id);
  if (edgeEl && edgeEl.g) edgeEl.g.classList.remove('relinking');
  if (layer) layer.querySelectorAll('.wb-edge-ep').forEach((g) => { g.style.opacity = ''; });
  drag = null;
}

/* 松手提交：只有有效新目标才 snapshot + 改该端字段；失败仅清预览、原线不动。 */
function end(ev, state) {
  if (!drag) return false;
  const d = drag;
  const target = ev && ev.type === 'pointercancel' ? null
    : targetAt(toWorld(ev, state), state, d);
  cleanup();
  B.render.hover(null);
  B.render.hidePreview();
  if (!target) return false;
  const edge = state.edges.find((e) => e.id === d.id);
  if (!edge) return false;
  const isFrom = d.end === 'from';
  const curNode = isFrom ? edge.fromNode : edge.toNode;
  const curSide = isFrom ? edge.fromSide : edge.toSide;
  if (curNode === target.node.id && curSide === target.side) return false;
  B.actions.snapshot();
  if (isFrom) { edge.fromNode = target.node.id; edge.fromSide = target.side; }
  else { edge.toNode = target.node.id; edge.toSide = target.side; }
  state.dirty = true;
  state.selEdge = edge.id;
  G.ui.toast('已重新连接');
  return true;
}

function cancel() { cleanup(); }

B.edgeRelink = { init, sync, start, move, end, cancel };
})(window.Garden);