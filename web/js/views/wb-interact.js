/* 白板交互层：单会话状态机（pan / move / resize / link），右键派发与快捷键。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const { MIN_W, MIN_H } = B.geo;
let state = null, dom = null, drag = null, ac = null;
let clickCandidate = null, inlineTimer = null;

function cancelInlineTimer() {
  if (inlineTimer) clearTimeout(inlineTimer);
  inlineTimer = null;
}

function toWorld(ev) {
  const box = dom.stage.getBoundingClientRect(), v = state.view;
  return { x: (ev.clientX - box.left - v.x) / v.k, y: (ev.clientY - box.top - v.y) / v.k };
}

function hitAt(ev) { return B.geo.hitTest(state.nodes, toWorld(ev), state.view.k); }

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

function beginRelink(ev) {
  if (!ev.target.closest || !ev.target.closest('.wb-edge-ep')) return false;
  if (!B.edgeRelink || !B.edgeRelink.start(ev, state)) return false;
  ev.preventDefault();
  dom.stage.setPointerCapture(ev.pointerId);
  drag = { kind: 'relink' };
  return true;
}

function startDrag(ev) {
  if (ev.button !== 0) return;
  // 工具条/新建条/右侧竖条都压在 stage 上：这里不放过的话会先 setPointerCapture 到 stage，
  // 后续 pointerup 的目标变成 stage —— 浏览器按「共同祖先」算 click，按钮根本收不到。
  if (ev.target.closest && ev.target.closest('.wb-tools, .wb-menu, .wb-dock, .wb-rail, .wb-inline-text')) return;
  cancelInlineTimer();
  clickCandidate = null;
  if (beginRelink(ev)) return;
  // 连线是 SVG 子元素，命中交给 .wb-edge-hit；不要落到下面的卡片上变成拖卡。
  const edgeEl = ev.target.closest && ev.target.closest('.wb-edge');
  if (edgeEl) {
    state.selEdge = edgeEl.dataset.id;
    state.sel = null;
    B.render.syncAll(state);
    return;
  }
  state.selEdge = null;
  const selectedBefore = state.sel;
  const pt = toWorld(ev), hit = B.geo.hitTest(state.nodes, pt, state.view.k);
  dom.stage.setPointerCapture(ev.pointerId);
  state.sel = hit ? hit.node.id : null;
  if (hit && hit.zone === 'move' && selectedBefore === hit.node.id
      && hit.node.type === 'text' && !hit.node.ref && !state.readonly) {
    clickCandidate = { id: hit.node.id, x: ev.clientX, y: ev.clientY };
  }
  B.render.syncAll(state);
  B.render.hover(null);
  if (state.readonly) {
    // 只读只禁编辑：空白处仍可平移、点卡片仍可选中，缩放走滚轮不受影响
    drag = hit ? null : { kind: 'pan', sx: ev.clientX, sy: ev.clientY,
      vx: state.view.x, vy: state.view.y };
    return;
  }
  if (!hit) drag = { kind: 'pan', sx: ev.clientX, sy: ev.clientY, vx: state.view.x, vy: state.view.y };
  else if (hit.zone === 'port') drag = { kind: 'link', id: hit.node.id, side: hit.dir,
    from: B.render.nodeOf(state, hit.node.id), pt: null };
  else if (hit.zone === 'edge' || hit.zone === 'corner') {
    const n = hit.node;
    state.live = n.id;
    drag = { kind: 'resize', id: n.id, dirs: dirsFrom(hit.dir), pt, x: n.x, y: n.y, w: n.w, h: n.h };
  } else {
    const n = hit.node;
    state.live = n.id;
    drag = { kind: 'move', id: n.id, pt, x: n.x, y: n.y };
  }
}

/* 撤销快照只在「真的动了」那一刻压一次：光点一下不该占一格撤销 */
function markChanged() {
  if (!drag || drag.snapped) return;
  drag.snapped = true;
  B.actions.snapshot();
}

function onMove(ev) {
  if (!drag) {
    // 指针在浮层上时不按画布算命中：否则底下的卡片会亮出挂点、光标变成 move
    if (ev.target.closest && ev.target.closest('.wb-dock, .wb-tools, .wb-rail')) return B.render.hover(null);
    return B.render.hover(hitAt(ev));
  }
  if (drag.kind === 'pan') {
    state.view.x = drag.vx + ev.clientX - drag.sx;
    state.view.y = drag.vy + ev.clientY - drag.sy;
    B.render.applyView(state.view);
    return;
  }
  const pt = toWorld(ev);
  if (drag.kind === 'relink') return B.edgeRelink.move(ev, state);
  if (drag.kind === 'move') return moveCard(pt);
  if (drag.kind === 'resize') return resizeCard(pt);
  if (drag.kind === 'link') return linkTo(pt);
}

function snapAxis(node, axis, value, size) {
  const lines = B.geo.candidates(state.nodes, node.id, axis);
  const r = B.geo.magnetic(value, size, lines);
  return { value: r.value, guide: r.guide ? { axis, v: r.guide.v } : null };
}

function moveCard(pt) {
  const node = B.render.nodeOf(state, drag.id);
  const dx = pt.x - drag.pt.x, dy = pt.y - drag.pt.y;
  const sx = snapAxis(node, 'x', drag.x + dx, node.w);
  const sy = snapAxis(node, 'y', drag.y + dy, node.h);
  if (sx.value === drag.x && sy.value === drag.y) return;   // 还没真的挪动：不压撤销
  markChanged();
  node.x = sx.value; node.y = sy.value;
  state.dirty = true;
  B.render.syncAll(state);
  B.render.guides([sx.guide, sy.guide].filter(Boolean));
}

/* 缩放与移动同一套吸附口径：被拖的那条边在别的卡片边线上做磁吸，
   对边钉住不动（几何换算全在 B.geo.resizeBox），吸上就画参考线。 */
function resizeCard(pt) {
  const node = B.render.nodeOf(state, drag.id);
  const box = B.geo.resizeBox(
    { x: drag.x, y: drag.y, w: drag.w, h: drag.h }, drag.dirs,
    { dx: pt.x - drag.pt.x, dy: pt.y - drag.pt.y },
    { x: B.geo.candidates(state.nodes, drag.id, 'x'),
      y: B.geo.candidates(state.nodes, drag.id, 'y') });
  if (box.x !== node.x || box.y !== node.y || box.w !== node.w || box.h !== node.h) {
    markChanged();
    Object.assign(node, { x: box.x, y: box.y, w: box.w, h: box.h });
    state.dirty = true;
    B.render.syncAll(state);
  }
  B.render.guides(box.guides);
}

/* 连线落点：允许自连（同一张卡换一条边），也允许落到任意边；
   待确认预览里的幽灵卡也算落点（命中后把线连进预览模型，不写 state）。 */
function ghostLink(pt) {
  if (!G.wbAi || !G.wbAi.hitGhostTarget) return null;
  const gh = G.wbAi.hitGhostTarget(pt, state.view.k);
  if (!gh || (gh.key === drag.id && gh.side === drag.side)) return null;
  return { ghost: true, key: gh.key, node: gh.node, side: gh.side };
}

function linkTarget(pt) {
  const gh = ghostLink(pt);
  if (gh) return gh;
  const hit = B.geo.hitTest(state.nodes, pt, state.view.k);
  if (!hit) return null;
  const side = hit.zone === 'port' || hit.zone === 'edge'
    ? hit.dir : B.geo.nearestSide(hit.node, pt);
  if (hit.node.id === drag.id && side === drag.side) return null;   // 同一挂点等于零长度线
  return { node: hit.node, side };
}

function linkTo(pt) {
  const target = linkTarget(pt);
  if (target) {
    B.render.hover(target.ghost ? null : { node: target.node, zone: 'port', dir: target.side });
    if (!target.ghost && B.route && B.render.previewPath) {
      B.render.previewPath(B.route.curve(drag.from, drag.side, target.node, target.side, state.nodes).d);
    } else B.render.preview(drag.from, drag.side, B.geo.anchor(target.node, target.side));
  } else {
    B.render.hover(null);
    B.render.preview(drag.from, drag.side, pt);
  }
}

function endDrag(ev) {
  if (!drag) return;
  if (clickCandidate && (ev.type === 'pointercancel'
      || Math.hypot(ev.clientX - clickCandidate.x, ev.clientY - clickCandidate.y) > 4)) {
    clickCandidate = null;
  }
  if (drag.kind === 'link') finishLink(toWorld(ev));
  if (drag.kind === 'relink' && B.edgeRelink) B.edgeRelink.end(ev, state);
  if (dom.stage.hasPointerCapture(ev.pointerId)) dom.stage.releasePointerCapture(ev.pointerId);
  drag = null;
  state.live = null;
  B.render.syncAll(state);
  B.render.hover(null);
  B.render.guides([]);
  B.render.hidePreview();
  /* 坐标 / 尺寸 / 连线在拖动中已 snapshot，但 syncAll 不重建 DOM、也不会刷按钮；
     不在这里同步的话，新开白板只拖一次时撤销键还是灰的（Ctrl+Z 有效但按钮点不动）。 */
  if (B.view) B.view.syncRail();
  // 拖拽期间到货的水合结果先压着，松手再重建，免得把正在拖的手势换掉
  if (state._rebuildAfterDrag) { state._rebuildAfterDrag = false; B.render.rebuild(state); }
  if (G.wbAi) G.wbAi.refresh();     // 真卡被拖走后，待确认预览的幽灵连线要跟着重算端点
}

function finishLink(pt) {
  const target = linkTarget(pt);
  if (!target) return G.ui.toast('松手落在空白处，没有建立连线');
  if (target.ghost) {
    if (G.wbAi && G.wbAi.connectFromReal) {
      G.wbAi.connectFromReal(drag.id, drag.side, target.key, target.side);
    }
    return;
  }
  markChanged();
  state.edges.push(B.geo.makeEdge(drag.id, target.node.id, drag.side, target.side));
  state.dirty = true;
  B.render.rebuild(state);
  G.ui.toast('已连到 ' + (target.node.text || (target.node.ref || '').split('/').pop() || '卡片'));
}

function onWheel(ev) {
  const ta = dom.stage.querySelector('.wb-inline-text');
  if (ta) {
    const r = ta.closest('.wb-card').getBoundingClientRect();
    if (ev.clientX >= r.left && ev.clientX <= r.right
        && ev.clientY >= r.top && ev.clientY <= r.bottom) {
      if (!(ev.target.closest && ev.target.closest('.wb-inline-text'))) {
        ev.preventDefault();
        const unit = ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? ta.clientHeight : 1;
        ta.scrollTop += ev.deltaY * unit;
      }
      return;
    }
  }
  ev.preventDefault();
  const box = dom.stage.getBoundingClientRect(), v = state.view;
  const mx = ev.clientX - box.left, my = ev.clientY - box.top;
  const wx = (mx - v.x) / v.k, wy = (my - v.y) / v.k;
  const next = Math.max(0.35, Math.min(2.2, v.k * (ev.deltaY > 0 ? 0.9 : 1.1)));
  v.x = mx - wx * next; v.y = my - wy * next; v.k = next;
  B.render.applyView(v);
}

function onClick(ev) {
  if (ev.detail !== 1) { cancelInlineTimer(); return; }
  const candidate = clickCandidate;
  clickCandidate = null;
  if (!candidate || (ev.target.closest && ev.target.closest('.wb-inline-text'))) return;
  const node = state.nodes.find((n) => n.id === candidate.id);
  if (!node || state.sel !== node.id || node.type !== 'text' || node.ref || state.readonly) return;
  cancelInlineTimer();
  inlineTimer = setTimeout(() => {
    inlineTimer = null;
    if (B.actions) B.actions.inline(node.id, { x: ev.clientX, y: ev.clientY });
  }, 260);
}

function onDblClick(ev) {
  cancelInlineTimer();
  if (ev.target.closest && ev.target.closest('.wb-dock, .wb-tools, .wb-rail, .wb-inline-text')) return;   // 双击浮层别再往下打洞
  if (ev.target.closest && ev.target.closest('.wb-edge, .wb-edge-ep')) return;   // 双击连线不碰它底下的卡片
  const hit = hitAt(ev);
  if (!hit) return;
  const node = hit.node;
  // 引用卡/附件卡双击＝打开指向的文件或笔记（走软件现成入口）；
  // 只有裸卡（文本/分组）和网页卡还保留「双击改内容/改地址」。
  if (node.ref && node.type !== 'web') B.actions.run('open', node.id);
  else B.actions.run('edit', node.id);
}

function onContext(ev) {
  if (ev.target.closest && ev.target.closest('.wb-inline-text')) return;
  ev.preventDefault();
  if (ev.target.closest && ev.target.closest('.wb-tools, .wb-dock, .wb-rail')) return;   // 浮层上右键不弹画布菜单
  const edgeEl = ev.target.closest && ev.target.closest('.wb-edge, .wb-edge-ep');
  if (edgeEl) {
    const edge = state.edges.find((e) => e.id === edgeEl.dataset.id);
    if (!edge) return;
    state.selEdge = edge.id;
    state.sel = null;
    B.render.syncAll(state);
    B.menu.show(B.menu.edgeItems(edge), ev.clientX, ev.clientY, (act) => {
      if (act === 'edge-direction') {
        B.menu.directions(ev.clientX, ev.clientY, B.edgeEdit.directionOf(edge),
          (d) => B.actions.run('edge-direction', d));
      } else B.actions.run(act);
    });
    return;
  }
  state.selEdge = null;
  const hit = hitAt(ev);
  state.sel = hit ? hit.node.id : null;
  state.anchor = toWorld(ev);            // 新建 / 粘贴落在右键处，不再一律丢到视图中心
  B.render.syncAll(state);
  // 右键已把 sel 落到这张卡，但菜单项仍显式带 id：跳转/打开不该受后续选中变化影响
  const target = hit ? hit.node.id : undefined;
  B.menu.show(hit ? B.menu.cardItems(hit.node) : B.menu.blankItems(state),
    ev.clientX, ev.clientY, (act) => B.actions.run(act, target));
}

function onKey(ev) {
  const t = ev.target;
  if (t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable)) return;  // 别抢输入框
  if (!(ev.ctrlKey || ev.metaKey)) {
    if (ev.key !== 'Backspace' || ev.altKey || ev.isComposing) return;
    if (!state || state.readonly) return;
    if (B.ai && B.ai.active && B.ai.active()) return;              // 幽灵预览里的退格由 wb-ghost-edit 处理
    if (document.querySelector('.wb-menu')) return;
    if (G.ctxmenuDialog && G.ctxmenuDialog.isOpen && G.ctxmenuDialog.isOpen()) return;
    if (t && t.closest && t.closest('button, a, .wb-tools, .wb-dock, .wb-rail')) return;
    if (state.selEdge) { ev.preventDefault(); B.actions.run('edge-delete'); }
    else if (state.sel) { ev.preventDefault(); B.actions.run('delete'); }
    return;
  }
  const k = ev.key.toLowerCase();
  if (k === 'c') B.actions.run('copy');
  else if (k === 'v') { ev.preventDefault(); B.actions.run('paste'); }
  // Ctrl+Shift+Z（通用）与 Ctrl+Y（Windows 习惯）都认作重做
  else if (k === 'z') { ev.preventDefault(); B.actions.run(ev.shiftKey ? 'redo' : 'undo'); }
  else if (k === 'y') { ev.preventDefault(); B.actions.run('redo'); }
}

function bind(refs, initialState) {
  if (ac) ac.abort();
  cancelInlineTimer();
  clickCandidate = null;
  ac = new AbortController();
  const sig = ac.signal;
  dom = refs;
  state = initialState;
  dom.stage.addEventListener('contextmenu', onContext, { signal: sig });
  document.addEventListener('keydown', onKey, { signal: sig });
  dom.stage.addEventListener('pointerdown', startDrag, { signal: sig });
  dom.stage.addEventListener('pointermove', onMove, { signal: sig });
  dom.stage.addEventListener('pointerup', endDrag, { signal: sig });
  dom.stage.addEventListener('pointercancel', endDrag, { signal: sig });
  dom.stage.addEventListener('pointerleave', () => B.render.hover(null), { signal: sig });
  dom.stage.addEventListener('wheel', onWheel, { passive: false, signal: sig });
  dom.stage.addEventListener('click', onClick, { signal: sig });
  dom.stage.addEventListener('dblclick', onDblClick, { signal: sig });
}

function unbind() {
  if (ac) { ac.abort(); ac = null; }
  cancelInlineTimer();
  clickCandidate = null;
  drag = null;
  if (B.edgeRelink) B.edgeRelink.cancel();
}

B.interact = { bind, unbind, toWorld, isDragging: () => !!drag };
})(window.Garden);
