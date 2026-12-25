/* 白板 AI 提案的幽灵层核心：会话状态、渲染、选中、工具条与预览内的增删改。
   幽灵卡 / 幽灵线像真卡一样可编辑（拖动、缩放、改字、连线、删除），但所有改动只落在
   预览会话 cur 上——不写 state、不置 dirty、不进撤销栈；点「应用到白板」时由 wb-ai 落板。
   指针手势状态机在 wb-ghost-edit.js；几何全部复用 B.geo，文本窗 / 方向菜单复用产品现有入口。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const NS = 'http://www.w3.org/2000/svg';
let sess = null;          // { core, cur }
let ac = null;            // 保留给外部探针的占位（窗口监听在 wb-ghost-drag）
let sel = null;           // { kind:'card', key } | { kind:'edge', edge }
let tool = null;          // 浮动的幽灵工具条（.wb-tools）
let cardEls = new Map();  // key -> 幽灵卡 DOM

function svgEl(tag, cls, parent) {
  const node = document.createElementNS(NS, tag);
  if (cls) node.setAttribute('class', cls);
  if (parent) parent.appendChild(node);
  return node;
}

function el(tag, cls, parent) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (parent) parent.appendChild(node);
  return node;
}

function state() { return sess && sess.core && sess.core.state ? sess.core.state() : null; }
function cur() { return sess ? sess.cur : null; }

function worldPt(ev) {
  const st = state(), box = sess.core.dom.stage.getBoundingClientRect(), v = st.view;
  return { x: (ev.clientX - box.left - v.x) / v.k, y: (ev.clientY - box.top - v.y) / v.k };
}

function toClient(pt) {
  const st = state(), box = sess.core.dom.stage.getBoundingClientRect(), v = st.view;
  return { x: box.left + pt.x * v.k + v.x, y: box.top + pt.y * v.k + v.y };
}

function ghostNode(it) {
  return { id: it.key, key: it.key, type: it.type === 'text' ? 'text' : 'file',
    x: it.x, y: it.y, w: it.w, h: it.h, ref: it.ref || '', text: it.text || '' };
}

function allNodes(c, exceptKey) {
  const st = state();
  const hidden = new Set();
  for (const it of c.items) if (it.existingId) hidden.add(it.existingId);
  for (const d of c.deletes || []) hidden.add(d.id);
  const real = st ? st.nodes.filter((n) => n && n.id !== exceptKey && !hidden.has(n.id)) : [];
  return real.concat(c.items.filter((it) => it.key !== exceptKey).map(ghostNode));
}

function editable() {
  const st = state();
  if (st && st.readonly) {
    G.ui.toast('白板现在是只读模式，不能调整预览');
    return false;
  }
  return true;
}

function sideOfHit(hit, node, pt) {
  return hit.zone === 'port' || hit.zone === 'edge' ? hit.dir : B.geo.nearestSide(node, pt);
}

function hitGhost(c, pt, k) {
  const hit = B.geo.hitTest(c.items.map(ghostNode), pt, k);
  if (!hit) return null;
  return { ghost: true, key: hit.node.key, node: hit.node, side: sideOfHit(hit, hit.node, pt) };
}

function hitTarget(c, pt, k) {
  const gh = hitGhost(c, pt, k);
  if (gh) return gh;
  const st = state();
  const hidden = new Set();
  for (const it of c.items) if (it.existingId) hidden.add(it.existingId);
  for (const d of c.deletes || []) hidden.add(d.id);
  const real = st ? st.nodes.filter((n) => !hidden.has(n.id)) : [];
  const hit = B.geo.hitTest(real, pt, k);
  if (!hit) return null;
  return { ghost: false, key: hit.node.id, node: hit.node, side: sideOfHit(hit, hit.node, pt) };
}

function refOf(target) { return target.ghost ? target.key : target.node.id; }

/* ---------------- 渲染 ---------------- */

function fillGhostBody(item, card) {
  if (item.type === 'text') {
    const box = el('div', 'wb-card-copy', card);
    if (!item.text) {
      box.textContent = '空白卡片';
      box.classList.add('ph');
    } else if (G.markdown && G.markdown.renderMarkdown) {
      box.innerHTML = G.markdown.renderMarkdown(item.text);
      box.classList.add('md');
    } else box.textContent = item.text;
    return;
  }
  if (item.type === 'note') {
    el('div', 'wb-card-note', card).textContent = item.name || (item.ref || '').split('/').pop();
    el('span', 'wb-ghost-kind', card).textContent = '笔记引用';
    return;
  }
  const kind = B.geo.fileKind(item.ref);
  if (kind === 'image' || kind === 'video') {
    const th = el('div', 'wb-card-thumb wb-card-thumb-' + kind, card);
    el('span', 'wb-thumb-tag', th).textContent = B.geo.fileLabel(item.ref);
    if (kind === 'video') el('span', 'wb-thumb-play', th);
  } else el('div', 'wb-card-filetype', card).textContent = B.geo.fileLabel(item.ref);
  el('span', 'wb-ghost-kind', card).textContent = '附件引用';
}

function ghostCard(item) {
  const card = el('div', 'wb-card wb-ghost wb-card-' + (item.type === 'text' ? 'text' : 'file')
    + (item.existingId ? ' wb-ghost-mod' : ''));
  card.dataset.key = item.key;
  el('span', 'wb-ghost-tag', card).textContent = item.existingId ? '预览·修改' : '预览';
  if (item.color) card.style.borderColor = item.color;
  fillGhostBody(item, card);
  for (const side of B.geo.SIDES) el('div', 'wb-port wb-port-' + side, card);
  for (const corner of ['nw', 'ne', 'sw', 'se']) el('div', 'wb-grip wb-grip-' + corner, card);
  return card;
}

function deleteOverlay(d) {
  const pseudo = Object.assign({}, d, { key: 'd:' + d.id });
  const card = ghostCard(pseudo);
  card.classList.add('wb-ghost-delete');
  card.querySelectorAll('.wb-port, .wb-grip').forEach((x) => x.remove());
  const tag = card.querySelector('.wb-ghost-tag');
  if (tag) tag.textContent = '待删除';
  return card;
}

function place(item, node) {
  node.style.transform = 'translate(' + item.x + 'px,' + item.y + 'px)';
  node.style.width = item.w + 'px';
  node.style.height = item.h + 'px';
}

function nodeOfRef(c, ref) {
  const item = c.items.find((it) => it.key === ref);
  if (item) return item;
  const upd = c.items.find((it) => it.existingId && it.existingId === ref);
  if (upd) return upd;
  const st = state();
  return st ? st.nodes.find((n) => n.id === ref) || null : null;
}

function edgeCurve(c, e) {
  const a = nodeOfRef(c, e.from), b = nodeOfRef(c, e.to);
  if (!a || !b) return null;
  return B.geo.bezier(a, B.layout.sideToward(a, b), b, B.layout.sideToward(b, a));
}

function edgeGroup(c, e, curve, idx) {
  const g = svgEl('g', 'wb-ghost-edge-g' + (sel && sel.kind === 'edge' && sel.edge === e ? ' selected' : ''), c.svg);
  g.dataset.idx = String(idx);
  svgEl('path', 'wb-ghost-edge-hit', g).setAttribute('d', curve.d);
  const line = svgEl('path', 'wb-ghost-edge', g);
  line.setAttribute('d', curve.d);
  if (e.color) line.style.stroke = e.color;
  const dir = e.dir || 'forward';
  const tips = [];
  if (dir !== 'none') tips.push(svgEl('path', 'wb-ghost-tip', g));
  if (dir === 'both') tips.push(svgEl('path', 'wb-ghost-tip', g));
  tips.forEach((tip, i) => {
    tip.setAttribute('d', B.render.tipPath(i ? curve.p : curve.q, i ? curve.c1 : curve.c2));
    if (e.color) tip.style.fill = e.color;
  });
  if (e.label) {
    const text = svgEl('text', 'wb-ghost-edge-label', g);
    text.setAttribute('text-anchor', 'middle');
    text.setAttribute('dy', '5');
    text.setAttribute('transform', 'translate(' + curve.mid.x + ',' + curve.mid.y + ')');
    if (e.color) text.style.fill = e.color;
    text.textContent = e.label;
  }
  return g;
}

function drawWires(c) {
  if (!c || !c.svg || !c.topSvg) return;
  c.svg.replaceChildren();
  c.topSvg.replaceChildren();
  c.edgeMid = null;
  c.edges.forEach((e, idx) => {
    const curve = edgeCurve(c, e);
    if (!curve) return;
    edgeGroup(c, e, curve, idx);
    if (!sel || sel.kind !== 'edge' || sel.edge !== e) return;
    c.edgeMid = curve.mid;
    for (const end of ['from', 'to']) {
      const pt = end === 'from' ? curve.p : curve.q;
      const dot = svgEl('circle', 'wb-ghost-edge-ep', c.topSvg);
      dot.dataset.end = end;
      dot.setAttribute('cx', pt.x);
      dot.setAttribute('cy', pt.y);
      dot.setAttribute('r', '6');
    }
  });
}

function hideTool() { if (tool) tool.classList.remove('on'); }

function positionTool() {
  if (!tool || !sel || !cur()) return;
  let pt = null;
  if (sel.kind === 'card') {
    const it = cur().items.find((i) => i.key === sel.key);
    if (!it) return;
    pt = { x: it.x + it.w / 2, y: it.y };
  } else {
    if (!cur().edgeMid) return;
    pt = cur().edgeMid;
  }
  const p = toClient(pt);
  const w = tool.offsetWidth || 110, h = tool.offsetHeight || 38;
  tool.style.left = Math.max(4, Math.min(p.x - w / 2, window.innerWidth - w - 4)) + 'px';
  tool.style.top = Math.max(4, p.y - h - 10) + 'px';
}

function toolDefs(kind) {
  if (kind === 'card') {
    const it = sel && sel.kind === 'card' ? cur().items.find((i) => i.key === sel.key) : null;
    const mod = !!(it && it.existingId);
    return [
      { act: 'delete', icon: 'trash', title: mod ? '撤销此修改' : '从预览移除' },
      { act: 'edit', icon: 'pencil', title: mod && it.type !== 'text' ? '引用卡文字不可改' : '编辑文本' },
      { act: 'focus', icon: 'fit', title: '聚焦卡片' },
    ];
  }
  const modEdge = !!(sel && sel.kind === 'edge' && sel.edge && sel.edge.existingId);
  return [{ act: 'delete', icon: 'trash', title: modEdge ? '撤销此修改' : '删除连线' },
    { act: 'direction', icon: 'swap', title: '直线方向' },
    { act: 'label', icon: 'pencil', title: '编辑文字' }];
}

function showTool(kind) {
  if (!tool) {
    tool = el('div', 'wb-tools wb-ghost-tools', sess.core.dom.stage);
    tool.addEventListener('pointerdown', (ev) => ev.stopPropagation());
  }
  tool.replaceChildren();
  for (const def of toolDefs(kind)) {
    const btn = el('button', null, tool);
    btn.type = 'button';
    btn.dataset.act = def.act;
    btn.title = def.title;
    btn.innerHTML = G.icons && G.icons.html ? G.icons.html(def.icon, 15) : def.title;
    btn.addEventListener('click', (ev) => { ev.stopPropagation(); if (B.ghostEdit) B.ghostEdit.act(def.act); });
  }
  tool.classList.add('on');
  positionTool();
}

function render(c) {
  if (!c || !sess) return;
  if (c.layer && c.layer.parentNode) c.layer.remove();
  const layer = el('div', 'wb-ghosts', sess.core.dom.world);
  const svg = svgEl('svg', 'wb-ghost-wires', layer);
  c.layer = layer;
  c.svg = svg;
  cardEls = new Map();
  for (const item of c.items) {
    const node = ghostCard(item);
    place(item, node);
    layer.appendChild(node);
    cardEls.set(item.key, node);
  }
  for (const d of c.deletes || []) {
    const node = deleteOverlay(d);
    place(d, node);
    layer.appendChild(node);
  }
  c.topSvg = svgEl('svg', 'wb-ghost-wires wb-ghost-top', layer);   // 端点手柄压在卡片上面
  if (B.ghostMarks) B.ghostMarks.apply(c);
  if (B.edgeRelink) B.edgeRelink.sync(state());
  if (sel && sel.kind === 'card' && !cardEls.has(sel.key)) sel = null;
  if (sel && sel.kind === 'edge' && c.edges.indexOf(sel.edge) < 0) sel = null;
  if (sel && sel.kind === 'card') cardEls.get(sel.key).classList.add('selected');
  drawWires(c);
  if (!sel) { hideTool(); return; }
  showTool(sel.kind);
}

function selectCard(key) {
  const c = cur();
  if (!c) return;
  sel = { kind: 'card', key };
  cardEls.forEach((n, k) => n.classList.toggle('selected', k === key));
  drawWires(c);
  showTool('card');
}

function selectEdge(edge) {
  const c = cur();
  if (!c) return;
  sel = { kind: 'edge', edge };
  cardEls.forEach((n) => n.classList.remove('selected'));
  drawWires(c);
  showTool('edge');
}

function deselect() {
  if (!sess) return;
  if (!sel) { hideTool(); return; }
  sel = null;
  hideTool();
  cardEls.forEach((n) => n.classList.remove('selected'));
  drawWires(cur());
}

/* ---------------- 生命周期与对外接口 ---------------- */

function open(core, c) {
  close();
  sess = { core, cur: c };
  sel = null;
  render(c);
  if (B.ghostEdit) B.ghostEdit.bind(core);
}

function close(c) {
  if (c && sess && sess.cur !== c) return;
  if (B.ghostEdit) B.ghostEdit.unbind();
  if (sess && sess.cur && sess.cur.layer && sess.cur.layer.parentNode) sess.cur.layer.remove();
  if (B.ghostMarks) B.ghostMarks.clear();
  if (B.edgeRelink) B.edgeRelink.sync(state());
  sess = null;
  sel = null;
  cardEls = new Map();
  if (tool) { tool.remove(); tool = null; }
  if (B.render) { B.render.guides([]); B.render.hidePreview(); }
}

function refresh(c) {
  if (!sess || sess.cur !== c) return;
  c.edges = c.edges.filter((e) => nodeOfRef(c, e.from) && nodeOfRef(c, e.to));
  if (B.ghostMarks) B.ghostMarks.apply(c);
  drawWires(c);
  positionTool();
}

function hitGhostTarget(c, pt, k) { return c ? hitGhost(c, pt, k) : null; }

function connectFromReal(c, fromId, key) {
  if (!c || !sess || sess.cur !== c || fromId === key || !editable()) return;
  if (!B.ghostEdit || !B.ghostEdit.addEdge(c, fromId, key)) return;
  render(c);
  G.ui.toast('已连到预览卡片');
}

B.ghostKit = { state, cur, worldPt, toClient, ghostNode, allNodes, editable, nodeOfRef,
  hitTarget, refOf, drawWires, render, positionTool, selectCard, selectEdge, deselect,
  selected: () => sel, core: () => (sess ? sess.core : null), cardOf: (key) => cardEls.get(key),
  toolRect: () => (tool ? tool.getBoundingClientRect() : { left: 100, right: 100, bottom: 100 }) };
B.ghost = { open, close, render, refresh, hitGhostTarget, connectFromReal, deselect };
})(window.Garden);
