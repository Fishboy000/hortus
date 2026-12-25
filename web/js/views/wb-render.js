/* 白板渲染层：DOM 卡片 + SVG 连线，共用一套世界坐标；拖动只改 transform/path。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const { anchor, bezier } = B.geo;
const cardEls = new Map();
const edgeEls = new Map();
let dom = null;

function el(tag, cls, parent) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (parent) parent.appendChild(node);
  return node;
}

function init(refs) {
  dom = refs;
  if (B.edgeRelink) B.edgeRelink.init(dom);
}

/* 操控点只做视觉提示，命中交给 geo.hitTest，避免隐藏点抢事件 */
function handles(card) {
  const h = { ports: {}, grips: {} };
  for (const side of B.geo.SIDES) h.ports[side] = el('div', 'wb-port wb-port-' + side, card);
  for (const corner of ['nw', 'ne', 'sw', 'se']) h.grips[corner] = el('div', 'wb-grip wb-grip-' + corner, card);
  card._h = h;
}

/* 引用名画在框外：兄弟节点跟随卡片坐标，pointer-events:none */
function outsideLabel(node, card) {
  if (!node.ref) return null;
  const label = el('div', 'wb-card-label', dom.cards);
  label.textContent = node.ref.split('/').pop();
  label.title = node.ref;
  dom.cards.insertBefore(label, card);
  return label;
}

/* 图片/视频引用卡的缩略图区。视频封面没缓存时后端回 404，
   借 attachcover 现场抽一帧（它会顺手回传落盘）；抽不到就收掉空 <img>，
   让下面的格式字样顶上，别留一个破图图标。 */
function fillThumb(thumb, node, kind) {
  if (node.thumbUrl) {
    const img = el('img', 'wb-thumb-img', thumb);
    img.src = node.thumbUrl;
    img.alt = '';
    img.draggable = false;
    if (kind === 'video') {
      img.addEventListener('error', () => {
        if (!node.thumbId || !G.attachcover || !G.attachcover.frame) {
          img.remove();
          return;
        }
        G.attachcover.frame({ id: node.thumbId }, 360, (blob) => {
          if (blob && img.isConnected) img.src = URL.createObjectURL(blob);
          else img.remove();
        });
      }, { once: true });
    }
  }
  el('span', 'wb-thumb-tag', thumb).textContent = B.geo.fileLabel(node.ref);
  if (kind === 'video') el('span', 'wb-thumb-play', thumb);
}

/* 卡片正文按 markdown 展示：# 标题、- 列表这些要变成排版，不是把符号原样摆在卡上。
   复用正文的 G.markdown（同一套渲染口径）；空文本仍走占位——渲染器的空态文案是
   「此节点暂无正文」，那是正文页用的，不该出现在白板卡上。 */
function cardText(box, text, ph) {
  if (!text) {
    box.textContent = ph || '';
    if (ph) box.classList.add('ph');
    return;
  }
  if (G.markdown && G.markdown.renderMarkdown) {
    box.innerHTML = G.markdown.renderMarkdown(text);
    box.classList.add('md');
  } else {
    box.textContent = text;                 // 脚本没加载时至少还能看见原文
  }
}

function cardOf(node) {
  const card = el('div', 'wb-card wb-card-' + node.type, dom.cards);
  card.dataset.id = node.id;
  if (node.type === 'group') card.style.zIndex = '0';   // 分组画在底层，别挡住框里的卡
  card._label = outsideLabel(node, card);
  const kind = B.geo.fileKind(node.ref);
  if (node.type === 'web') {
    el('div', 'wb-card-link', card).textContent = node.ref.replace(/^https?:\/\//, '');
    el('div', 'wb-card-body', card).textContent = '网页引用 · 双击改地址';
  } else if (!node.ref) {
    // 裸卡分两种：分组当框名用（短、要当标题），文本卡是「一段文字」——
    // 编辑窗能写多行，所以按正文渲染（pre-wrap + 裁切），不能再塞进 15px 的单行标题。
    if (node.type === 'group') {
      el('div', 'wb-card-title', card).textContent = node.text || '分组';
    } else {
      cardText(el('div', 'wb-card-copy', card), node.text, '空白卡片');
    }
  } else if (kind === 'note') {
    cardText(el('div', 'wb-card-note', card), node.content || node.text, '');
  } else if (kind === 'image' || kind === 'video') {
    fillThumb(el('div', 'wb-card-thumb wb-card-thumb-' + kind, card), node, kind);
  } else {
    // 到这儿只剩「引用了一个认不出类型的东西」（未知后缀）：照样给格式字样，
    // 别再提示「双击改标题」——引用卡的文字跟着文件走，白板里改不了。
    el('div', 'wb-card-filetype', card).textContent = B.geo.fileLabel(node.ref);
  }
  handles(card);
  return card;
}

const NS = 'http://www.w3.org/2000/svg';

/* 箭头自己画，不用 SVG marker：marker 不继承线的颜色、refX 还会让线从箭头尖后面穿出去。
   tip 是尖端（正好落在卡片边），back 是从尖端指向三角形底边的单位向量（朝卡片外侧）。 */
const TIP_LEN = 12, TIP_HALF = 5;

function tipPath(tip, ctrl) {
  const dx = ctrl.x - tip.x, dy = ctrl.y - tip.y;
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len, uy = dy / len;
  const bx = tip.x + ux * TIP_LEN, by = tip.y + uy * TIP_LEN;
  const px = -uy * TIP_HALF, py = ux * TIP_HALF;
  return 'M' + tip.x + ',' + tip.y + 'L' + (bx + px) + ',' + (by + py)
    + 'L' + (bx - px) + ',' + (by - py) + 'Z';
}

/* 沿 hit 曲线取 [from,to] 的折线路径。8px 一段足够贴合贝塞尔，
   比在弧长上反解三次曲线参数简单，缩放后也看不出折点。 */
function slicePath(hit, from, to) {
  if (to - from < 0.5) return '';
  const steps = Math.max(2, Math.ceil((to - from) / 8));
  let d = '';
  for (let i = 0; i <= steps; i++) {
    const p = hit.getPointAtLength(from + (to - from) * i / steps);
    d += (i ? 'L' : 'M') + p.x.toFixed(1) + ',' + p.y.toFixed(1);
  }
  return d;
}

/* 文字水平排版，断口沿曲线切线方向：把文字外接框投影到切线上，
   横线取文字宽、竖线取文字高、斜线取两者投影之和——三种方向都不会压字。 */
function labelHalfGap(hit, text) {
  const len = hit.getTotalLength();
  const mid = len / 2;
  const a = hit.getPointAtLength(Math.max(0, mid - 3));
  const b = hit.getPointAtLength(Math.min(len, mid + 3));
  const ang = Math.atan2(b.y - a.y, b.x - a.x);
  const half = Math.abs(Math.cos(ang)) * (text.getComputedTextLength() / 2 + 8)
    + Math.abs(Math.sin(ang)) * (9 + 6);
  return Math.max(0, Math.min(half, mid - 10));
}

function edgeOf(edge) {
  const g = document.createElementNS(NS, 'g');
  g.setAttribute('class', 'wb-edge');
  g.dataset.id = edge.id;
  // hit 始终保留整条曲线：既做点击命中，又做长度/中点/切线的测量基准。
  // 可见线拆成两段，中段留给文字；两段都吃 .wb-edge-line 的同一套样式。
  const hit = document.createElementNS(NS, 'path');
  hit.setAttribute('class', 'wb-edge-hit');
  const lineA = document.createElementNS(NS, 'path');
  lineA.setAttribute('class', 'wb-edge-line');
  const lineB = document.createElementNS(NS, 'path');
  lineB.setAttribute('class', 'wb-edge-line');
  const tipStart = document.createElementNS(NS, 'path');
  tipStart.setAttribute('class', 'wb-edge-tip wb-edge-tip-start');
  const tipEnd = document.createElementNS(NS, 'path');
  tipEnd.setAttribute('class', 'wb-edge-tip wb-edge-tip-end');
  const text = document.createElementNS(NS, 'text');
  text.setAttribute('class', 'wb-edge-label');
  text.setAttribute('text-anchor', 'middle');
  text.setAttribute('dy', '5');
  g.append(hit, lineA, lineB, tipStart, tipEnd, text);
  dom.edges.appendChild(g);
  return { g, hit, lineA, lineB, tipStart, tipEnd, text };
}

function rebuild(state) {
  cardEls.clear();
  edgeEls.clear();
  dom.cards.replaceChildren();
  dom.edges.querySelectorAll('.wb-edge').forEach((g) => g.remove());  // 只清连线，预览线留着
  for (const n of state.nodes) cardEls.set(n.id, cardOf(n));
  for (const e of state.edges) edgeEls.set(e.id, edgeOf(e));
  syncAll(state);
  if (B.view) B.view.syncRail();     // 撤销/重做按钮的可用性跟着栈深走
}

function nodeOf(state, id) { return state.nodes.find((n) => n.id === id); }

/* 只读态整条藏起来：按钮留着也是点了没反应，不如不出现 */
function syncDock(s) {
  const bar = dom.dock;
  if (!bar) return;
  const off = !!s.readonly;
  if (bar.classList.contains('off') !== off) bar.classList.toggle('off', off);
}

/* 拖动时只改 transform/path，不重建 DOM（保住 pointer capture） */
function syncCard(state, n) {
  const card = cardEls.get(n.id);
  if (!card) return;
  card.style.transform = 'translate(' + n.x + 'px,' + n.y + 'px)';
  card.style.width = n.w + 'px';
  card.style.height = n.h + 'px';
  card.style.borderColor = n.color || '';
  card.classList.toggle('selected', state.sel === n.id);
  if (card._label) {
    card._label.style.transform = 'translate(' + n.x + 'px,' + (n.y - 22) + 'px)';
    card._label.style.maxWidth = n.w + 'px';
  }
}

function syncEdgeLabel(edge, e, curve) {
  edge.text.style.display = e.label ? '' : 'none';
  if (!e.label) {
    edge.lineA.setAttribute('d', curve.d);
    edge.lineB.setAttribute('d', '');
    return;
  }
  edge.text.textContent = e.label;
  const len = edge.hit.getTotalLength(), mid = len / 2, gap = labelHalfGap(edge.hit, edge.text);
  // 断口居中在文字上：线不再从字里穿过去；hit 仍是整条，点哪儿都能选中。
  edge.lineA.setAttribute('d', slicePath(edge.hit, 0, mid - gap));
  edge.lineB.setAttribute('d', slicePath(edge.hit, mid + gap, len));
  const at = edge.hit.getPointAtLength(mid);
  edge.text.setAttribute('transform', 'translate(' + at.x + ',' + at.y + ')');
}

function syncEdge(state, e) {
  const edge = edgeEls.get(e.id);
  const a = nodeOf(state, e.fromNode), b = nodeOf(state, e.toNode);
  if (!edge || !a || !b) return;
  const curve = B.route ? B.route.curve(a, e.fromSide, b, e.toSide, state.nodes)
    : bezier(a, e.fromSide, b, e.toSide);
  edge.hit.setAttribute('d', curve.d);
  edge.g.classList.toggle('live', !!state.live && (e.fromNode === state.live || e.toNode === state.live));
  edge.g.classList.toggle('selected', state.selEdge === e.id);
  edge.lineA.style.stroke = e.color || '';
  edge.lineB.style.stroke = e.color || '';
  edge.tipStart.style.display = e.fromEnd === 'arrow' ? '' : 'none';
  edge.tipEnd.style.display = e.toEnd === 'none' ? 'none' : '';
  if (e.fromEnd === 'arrow') {
    edge.tipStart.setAttribute('d', tipPath(curve.p, curve.c1));
    edge.tipStart.style.fill = e.color || '';
  }
  if (e.toEnd !== 'none') {
    edge.tipEnd.setAttribute('d', tipPath(curve.q, curve.c2));
    edge.tipEnd.style.fill = e.color || '';
  }
  syncEdgeLabel(edge, e, curve);
}

function syncAll(state) {
  for (const n of state.nodes) syncCard(state, n);
  for (const e of state.edges) syncEdge(state, e);
  if (B.edgeRelink) B.edgeRelink.sync(state);
  placeTools(state);
  syncDock(state);
}

function hover(hit) {
  for (const card of cardEls.values()) {
    card.classList.remove('near-top', 'near-right', 'near-bottom', 'near-left');
    for (const p of Object.values(card._h.ports)) p.classList.remove('near');
    for (const g of Object.values(card._h.grips)) g.classList.remove('near');
    card.style.cursor = '';
  }
  if (!hit) return;
  const card = cardEls.get(hit.node.id);
  if (!card) return;
  // 只读态不提示任何编辑手势（挂点/resize 光标），否则看着像能改
  if (dom.state && dom.state.readonly) { card.style.cursor = 'pointer'; return; }
  if (hit.zone === 'port') {
    card._h.ports[hit.dir].classList.add('near');
    card.style.cursor = 'crosshair';
  } else if (hit.zone === 'edge') {
    card.classList.add('near-' + hit.dir);
    card.style.cursor = hit.dir === 'left' || hit.dir === 'right' ? 'ew-resize' : 'ns-resize';
  } else if (hit.zone === 'corner') {
    card._h.grips[hit.dir].classList.add('near');
    card.style.cursor = hit.dir === 'nw' || hit.dir === 'se' ? 'nwse-resize' : 'nesw-resize';
  } else card.style.cursor = 'move';
}

function applyView(view) {
  dom.world.style.transform = 'translate(' + view.x + 'px,' + view.y + 'px) scale(' + view.k + ')';
  if (dom.tools) placeTools();
}

/* 工具条跟选中卡片走，按屏幕坐标定位（不受画布缩放影响） */
function placeTools(stateRef) {
  const s = stateRef || dom.state;
  if (!s) return;
  const bar = dom.tools;
  if (bar) {
    const node = s.nodes.find((n) => n.id === s.sel);
    if (!node) bar.classList.remove('on');
    else {
      // 先亮出来再量宽度：display:none 时 offsetWidth 是 0，第一次会定位到"居中偏右"
      bar.classList.add('on');
      const box = dom.stage.getBoundingClientRect();
      const x = box.left + node.x * s.view.k + s.view.x;
      const y = box.top + node.y * s.view.k + s.view.y;
      bar.style.left = Math.max(4, x + node.w * s.view.k / 2 - bar.offsetWidth / 2) + 'px';
      bar.style.top = Math.max(4, y - bar.offsetHeight - 10) + 'px';
    }
  }
  placeEdgeTools(s);
}

/* 连线工具条钉在曲线中点的正上方；getScreenCTM 把世界坐标连同平移缩放一起换算，
   别拿 state.view 手算——SVG 那层还套着 stage 偏移。 */
function placeEdgeTools(s) {
  const bar = dom.edgeTools;
  if (!bar) return;
  const edge = s.edges.find((e) => e.id === s.selEdge);
  const el = edge && edgeEls.get(edge.id);
  const m = el && el.hit.getScreenCTM();
  if (!el || !m || s.readonly) { bar.classList.remove('on'); return; }
  const pt = el.hit.getPointAtLength(el.hit.getTotalLength() / 2).matrixTransform(m);
  bar.classList.add('on');
  bar.style.left = Math.max(4, Math.min(pt.x - bar.offsetWidth / 2,
    window.innerWidth - bar.offsetWidth - 4)) + 'px';
  bar.style.top = Math.max(4, pt.y - bar.offsetHeight - 14) + 'px';
}

function guides(lines) {
  dom.guides.replaceChildren();
  for (const line of lines) {
    const g = el('div', 'wb-guide wb-guide-' + line.axis, dom.guides);
    g.style[line.axis === 'x' ? 'left' : 'top'] = line.v + 'px';
  }
}

function preview(from, side, pt) {
  const a = anchor(from, side), c = B.geo.outward(a, side, 60);
  dom.preview.setAttribute('d', 'M' + a.x + ',' + a.y + ' C' + c.x + ',' + c.y + ' ' + pt.x + ',' + pt.y + ' ' + pt.x + ',' + pt.y);
  dom.preview.classList.remove('off');
}

function previewPath(d) {
  dom.preview.setAttribute('d', d);
  dom.preview.classList.remove('off');
}

function hidePreview() { dom.preview.classList.add('off'); }

function toast(msg) { G.ui.toast(msg); }

B.render = { init, rebuild, syncAll, hover, applyView, placeTools, guides, preview, previewPath,
  hidePreview, toast, cardEls, edgeEls, nodeOf, tipPath };
})(window.Garden);
