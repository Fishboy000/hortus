/* 白板 AI 幽灵层的指针手势状态机：选中 / 移动 / 缩放 / 端口连线 / 连线端点重连 /
   右键菜单 / 双击改字 / Delete 删除。只改预览会话（通过 B.ghostKit），不写 state、不进撤销栈。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
let core = null;
let ac = null;
let drag = null;

function K() { return B.ghostKit; }

/* ---------------- 预览内编辑动作（工具条 / 右键 / 双击 / Delete 共用） ---------------- */

function itemLabel(it) {
  if (it.type === 'text') return String(it.text || '空白卡片').split('\n')[0].slice(0, 16);
  return it.name || (it.ref || '').split('/').pop() || '卡片';
}

function removeItem(item) {
  const c = K().cur();
  if (!c || !K().editable()) return;
  c.items = c.items.filter((it) => it.key !== item.key);
  c.edges = c.edges.filter((e) => e.from !== item.key && e.to !== item.key);
  K().render(c);
  G.ui.toast(item.existingId
    ? '已撤销对「' + itemLabel(item) + '」的修改；原卡片保持不变'
    : '已从预览移除「' + itemLabel(item) + '」');
}

function removeEdge(edge) {
  const c = K().cur();
  if (!c || !K().editable()) return;
  c.edges = c.edges.filter((e) => e !== edge);
  K().render(c);
  G.ui.toast(edge.existingId ? '已撤销对这条连线的修改' : '已从预览移除连线');
}

function addEdge(c, from, to) {
  if (from === to) return false;
  if (c.edges.some((e) => e.from === from && e.to === to)) {
    G.ui.toast('这两张卡之间已经有连线了');
    return false;
  }
  c.edges.push({ from, to, dir: 'forward', label: '' });
  return true;
}

function editText(item) {
  if (!B.textEdit || !K().editable()) return;
  if (item.type !== 'text') {
    G.ui.toast('引用卡的文字跟着文件名走，预览里不能改');
    return;
  }
  B.textEdit.open({ text: item.text || '' }, (text) => {
    const c = K().cur();
    if (!c) return;
    item.text = String(text || '').slice(0, 2000);
    if (!item.manualSize && !item.existingId) {
      const s = B.layout.estimateSize(item);
      item.w = s.w;
      item.h = s.h;
    }
    K().render(c);
    K().selectCard(item.key);
  }, { title: '编辑预览卡片', hint: '保存后仍可继续拖动 / 调尺寸，点「应用到白板」才写入' });
}

function editEdgeLabel(edge) {
  if (!B.textEdit || !K().editable()) return;
  B.textEdit.open({ text: edge.label || '' }, (text) => {
    const next = String(text || '').trim().slice(0, 120);
    if (next === (edge.label || '')) return;
    edge.label = next;
    K().render(K().cur());
  }, { title: '连线文字', hint: '这段文字显示在连线中点' });
}

function openDirections(edge) {
  if (!K().editable()) return;
  const r = K().toolRect();
  B.menu.directions(r.left + r.width / 2, r.bottom + 4, edge.dir || 'forward', (d) => {
    edge.dir = d;
    K().render(K().cur());
  });
}

function focusItem(item) {
  const core = K().core(), st = K().state();
  if (!core || !st) return;
  const box = core.dom.stage.getBoundingClientRect();
  const k = st.view.k;
  st.view.x = box.width / 2 - (item.x + item.w / 2) * k;
  st.view.y = box.height / 2 - (item.y + item.h / 2) * k;
  core.applyView(st.view);
  K().positionTool();
}

function act(name) {
  const sel = K().selected();
  if (!sel || !K().editable()) return;
  if (sel.kind === 'card') {
    const item = K().cur().items.find((it) => it.key === sel.key);
    if (!item) return;
    if (name === 'delete') removeItem(item);
    else if (name === 'edit') editText(item);
    else if (name === 'focus') focusItem(item);
    return;
  }
  if (name === 'delete') removeEdge(sel.edge);
  else if (name === 'direction') openDirections(sel.edge);
  else if (name === 'label') editEdgeLabel(sel.edge);
}

function dirsFrom(dir) {
  if (dir === 'nw') return ['n', 'w'];
  if (dir === 'ne') return ['n', 'e'];
  if (dir === 'sw') return ['s', 'w'];
  if (dir === 'se') return ['s', 'e'];
  if (dir === 'top') return ['n'];
  if (dir === 'bottom') return ['s'];
  if (dir === 'left') return ['w'];
  return ['e'];
}

function moveDrag(ev) {
  const c = K().cur(), item = drag.item;
  const pt = K().worldPt(ev);
  const others = K().allNodes(c, item.key);
  const rx = B.geo.magnetic(drag.x + pt.x - drag.pt.x, item.w, B.geo.candidates(others, item.key, 'x'));
  const ry = B.geo.magnetic(drag.y + pt.y - drag.pt.y, item.h, B.geo.candidates(others, item.key, 'y'));
  item.x = rx.value;
  item.y = ry.value;
  drag.node.style.transform = 'translate(' + item.x + 'px,' + item.y + 'px)';
  K().drawWires(c);
  K().positionTool();
  B.render.guides([rx.guide && { axis: 'x', v: rx.guide.v },
    ry.guide && { axis: 'y', v: ry.guide.v }].filter(Boolean));
}

function resizeDrag(ev) {
  const c = K().cur(), item = drag.item;
  const pt = K().worldPt(ev);
  const others = K().allNodes(c, item.key);
  const box = B.geo.resizeBox({ x: drag.x, y: drag.y, w: drag.w, h: drag.h }, drag.dirs,
    { dx: pt.x - drag.pt.x, dy: pt.y - drag.pt.y },
    { x: B.geo.candidates(others, item.key, 'x'), y: B.geo.candidates(others, item.key, 'y') });
  Object.assign(item, { x: box.x, y: box.y, w: box.w, h: box.h, manualSize: true });
  drag.node.style.transform = 'translate(' + item.x + 'px,' + item.y + 'px)';
  drag.node.style.width = item.w + 'px';
  drag.node.style.height = item.h + 'px';
  K().drawWires(c);
  K().positionTool();
  B.render.guides(box.guides);
}

function linkDrag(ev) {
  const c = K().cur();
  const pt = K().worldPt(ev);
  const t = K().hitTarget(c, pt, K().state().view.k);
  const ok = t && K().refOf(t) !== drag.item.key ? t : null;
  drag.target = ok;
  B.render.preview(K().ghostNode(drag.item), drag.side, ok ? B.geo.anchor(ok.node, ok.side) : pt);
}

function relinkDrag(ev) {
  const c = K().cur();
  const t = K().hitTarget(c, K().worldPt(ev), K().state().view.k);
  if (!t) return;
  const ref = K().refOf(t);
  const other = drag.end === 'from' ? drag.edge.to : drag.edge.from;
  if (ref !== other && drag.edge[drag.end] !== ref) {
    drag.edge[drag.end] = ref;
    drag.changed = true;
    K().drawWires(c);
  }
}

function onMove(ev) {
  if (!drag || ev.pointerId !== drag.id) return;
  if (drag.kind === 'move') moveDrag(ev);
  else if (drag.kind === 'resize') resizeDrag(ev);
  else if (drag.kind === 'link') linkDrag(ev);
  else if (drag.kind === 'relink') relinkDrag(ev);
}

function onUp(ev) {
  if (!drag || ev.pointerId !== drag.id) return;
  const d = drag;
  drag = null;
  const c = K().cur();
  if (!c) return;
  B.render.guides([]);
  if (d.kind === 'link') {
    B.render.hidePreview();
    if (d.target && addEdge(c, d.item.key, K().refOf(d.target))) {
      K().render(c);
      G.ui.toast('已添加预览连线');
    }
  } else if (d.kind === 'relink') {
    if (!d.changed && d.orig !== undefined) d.edge[d.end] = d.orig;
    K().render(c);
  } else K().positionTool();
}

function startCardDrag(ev, item, pt, st, hit) {
  ev.preventDefault(); ev.stopPropagation();
  K().selectCard(item.key);
  if (!st || st.readonly) return true;
  const node = K().cardOf(item.key);
  if (!hit) return true;
  if (hit.zone === 'port') drag = { kind: 'link', item, side: hit.dir, target: null, id: ev.pointerId };
  else if (hit.zone === 'corner' || hit.zone === 'edge') {
    drag = { kind: 'resize', item, dirs: dirsFrom(hit.dir), pt, x: item.x, y: item.y,
      w: item.w, h: item.h, node, id: ev.pointerId };
  } else drag = { kind: 'move', item, pt, x: item.x, y: item.y, node, id: ev.pointerId };
  return true;
}

function startPointer(ev) {
  if (ev.button !== 0 || !K() || !K().cur()) return false;
  const st = K().state(), target = ev.target;
  if (!target || !target.closest) return false;
  const ep = target.closest('.wb-ghost-edge-ep');
  if (ep) {
    const sel = K().selected();
    if (!sel || sel.kind !== 'edge' || !st || st.readonly) return false;
    ev.preventDefault(); ev.stopPropagation();
    drag = { kind: 'relink', edge: sel.edge, end: ep.dataset.end,
      orig: sel.edge[ep.dataset.end], changed: false, id: ev.pointerId };
    return true;
  }
  const c = K().cur();
  const pt = K().worldPt(ev);
  let geo = null;
  const hitEl = target.closest('.wb-ghost-edge-hit');
  if (hitEl) {
    // 挂点 / 角点露在卡片边框外，会和连线命中带重叠：几何命中挂点/角点时才归卡片
    geo = B.geo.hitTest(c.items.map(K().ghostNode), pt, st ? st.view.k : 1);
    const handle = geo && (geo.zone === 'port' || geo.zone === 'corner');
    if (!handle) {
      ev.preventDefault(); ev.stopPropagation();
      const g = hitEl.closest('.wb-ghost-edge-g');
      const edge = g ? c.edges[Number(g.dataset.idx)] : null;
      if (edge) K().selectEdge(edge);
      return true;
    }
  }
  // 挂点 / 缩放手柄有一半露在卡片边框外：DOM 命中不了时用几何命中兜底（与真卡同一口径）
  const cardEl = target.closest('.wb-ghost');
  let item = cardEl ? c.items.find((it) => it.key === cardEl.dataset.key) : null;
  if (!item && geo) item = c.items.find((it) => it.key === geo.node.key);
  if (!item) {
    geo = B.geo.hitTest(c.items.map(K().ghostNode), pt, st ? st.view.k : 1);
    if (!geo) return false;                   // 没点到幽灵卡：不拦，交给画布平移 / 真卡交互
    item = c.items.find((it) => it.key === geo.node.key);
  }
  if (!item) return false;
  const hit = geo || B.geo.hitTest([K().ghostNode(item)], pt, st ? st.view.k : 1);
  return startCardDrag(ev, item, pt, st, hit);
}
function onContext(ev) {
  const c = K() && K().cur();
  if (!c) return;
  const target = ev.target;
  const hitEl = target.closest && target.closest('.wb-ghost-edge-hit');
  if (hitEl) {
    ev.preventDefault(); ev.stopPropagation();
    const g = hitEl.closest('.wb-ghost-edge-g');
    const edge = g ? c.edges[Number(g.dataset.idx)] : null;
    if (!edge) return;
    K().selectEdge(edge);
    B.menu.show([
      { id: 'delete', label: edge.existingId ? '撤销此修改' : '删除连线', icon: 'trash', danger: true },
      { id: 'direction', label: '直线方向', icon: 'swap' },
      { id: 'label', label: edge.label ? '编辑文字' : '添加文字', icon: 'pencil' },
    ], ev.clientX, ev.clientY, (act) => {
      if (act === 'direction') openDirections(edge);
      else if (act === 'label') editEdgeLabel(edge);
      else if (act === 'delete') removeEdge(edge);
    });
    return;
  }
  // 连线 hit 在 SVG 里；卡片命中不了时用几何兜底（手柄露在边框外时右键也能命中卡片）
  let card = target.closest && target.closest('.wb-ghost');
  let item = card ? c.items.find((it) => it.key === card.dataset.key) : null;
  if (!item) {
    const gh = B.geo.hitTest(c.items.map(K().ghostNode), K().worldPt(ev), K().state().view.k);
    item = gh ? c.items.find((it) => it.key === gh.node.key) : null;
  }
  if (!item) return;
  ev.preventDefault(); ev.stopPropagation();
  K().selectCard(item.key);
  B.menu.show([
    { id: 'edit', label: item.type === 'text' ? '编辑文本' : '引用卡文字不可改', icon: 'pencil' },
    { id: 'delete', label: item.existingId ? '撤销此修改' : '从预览移除', icon: 'trash', danger: true },
  ], ev.clientX, ev.clientY, (act) => {
    if (act === 'edit') editText(item);
    else if (act === 'delete') removeItem(item);
  });
}

function onDblClick(ev) {
  if (!K() || !K().cur()) return;
  const target = ev.target;
  const card = target.closest && target.closest('.wb-ghost');
  let item = card ? K().cur().items.find((it) => it.key === card.dataset.key) : null;
  if (!item) {
    const gh = B.geo.hitTest(K().cur().items.map(K().ghostNode), K().worldPt(ev), K().state().view.k);
    item = gh ? K().cur().items.find((it) => it.key === gh.node.key) : null;
  }
  if (!item) return;
  ev.preventDefault(); ev.stopPropagation();
  editText(item);
}

function layerMove(ev) {
  if (ev.target && ev.target.closest && ev.target.closest('.wb-ghost')) ev.stopPropagation();
}

function onStageDown(ev) {
  const t = ev.target;
  if (t && t.closest && t.closest('.wb-tools, .wb-menu')) return;
  if (startPointer(ev)) return;
  if (t && t.closest && t.closest('.wb-ghosts')) return;
  K().deselect();
}

function onKey(ev) {
  const sel = K() && K().selected();
  if (!sel || !K().editable()) return;
  const t = ev.target;
  if (t && (/^(INPUT|TEXTAREA)$/.test(t.tagName) || t.isContentEditable)) return;
  if (G.ctxmenuDialog && G.ctxmenuDialog.isOpen && G.ctxmenuDialog.isOpen()) return;
  if (ev.key !== 'Delete' && ev.key !== 'Backspace') return;
  ev.preventDefault(); ev.stopPropagation();
  if (sel.kind === 'card') {
    const item = K().cur().items.find((it) => it.key === sel.key);
    if (item) removeItem(item);
  } else removeEdge(sel.edge);
}

function onWheel() { setTimeout(() => { if (K()) K().positionTool(); }, 0); }

function bind(c) {
  unbind();
  core = c;
  ac = new AbortController();
  const sig = ac.signal;
  window.addEventListener('pointermove', onMove, { capture: true, signal: sig });
  window.addEventListener('pointerup', onUp, { capture: true, signal: sig });
  window.addEventListener('pointercancel', onUp, { capture: true, signal: sig });
  window.addEventListener('keydown', onKey, { capture: true, signal: sig });
  core.dom.stage.addEventListener('pointerdown', onStageDown, { capture: true, signal: sig });
  core.dom.stage.addEventListener('pointermove', layerMove, { capture: true, signal: sig });
  core.dom.stage.addEventListener('contextmenu', onContext, { capture: true, signal: sig });
  core.dom.stage.addEventListener('dblclick', onDblClick, { capture: true, signal: sig });
  core.dom.stage.addEventListener('wheel', onWheel, { passive: true, signal: sig });
}

function unbind() {
  if (ac) { ac.abort(); ac = null; }
  drag = null;
  core = null;
}

B.ghostEdit = { bind, unbind, act, addEdge };
})(window.Garden);
