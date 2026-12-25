/* 白板 AI 提案的预览生命周期与落板（只操作当前打开的那块板）。
   流程：gardener 结果里的 board_proposal → 新卡走 layoutNewCards、已有卡/线的修改与删除
   转成预览项 → wb-ghost 挂幽灵卡 / 幽灵连线 / 待删除占位（可像真卡一样编辑）→
   用户在聊天卡点「应用到白板」→ snapshot 一次（整批只占一格撤销，带批次标记）→
   把新增 / 修改 / 删除一起写进 state → rebuild/存盘 → 清幽灵层。
   本文件只管会话模型与确认/撤销；幽灵层的 DOM 与交互在 wb-ghost.js。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
let core = null;          // { attId(), state(), dom, rebuild, applyView, save }
let cur = null;           // 预览会话 { id, attId, proposal, items, edges, deletes, edgeDeletes, hooks }

function bind(c) { core = c; }

function stateNow() { return core && core.state ? core.state() : null; }

/* 单个预览盒是否已基本可见（至少 92% 面积落在视口里）；任一变更项看不全就 fit。 */
function boxSeen(b, vx0, vy0, vx1, vy1) {
  const area = (b.maxX - b.minX) * (b.maxY - b.minY);
  if (area <= 0) return true;
  const w = Math.max(0, Math.min(b.maxX, vx1) - Math.max(b.minX, vx0));
  const h = Math.max(0, Math.min(b.maxY, vy1) - Math.max(b.minY, vy0));
  return w * h >= area * 0.92;
}

/* 预览里有改动项看不全时，把视口调到刚好看得见板面 + 幽灵卡（全可见则不动视口）。 */
function ensureVisible() {
  const st = stateNow();
  const dom = core && core.dom;
  if (!st || !dom || !dom.stage || !B.view || !B.view.fit || !cur) return;
  const boxes = cur.items.concat(cur.deletes || []);
  const box = dom.stage.getBoundingClientRect();
  if (!boxes.length || !box.width || !box.height) return;
  const v = st.view;
  const vx0 = (0 - v.x) / v.k, vy0 = (0 - v.y) / v.k;
  const vx1 = (box.width - v.x) / v.k, vy1 = (box.height - v.y) / v.k;
  if (boxes.every((b) => boxSeen(b, vx0, vy0, vx1, vy1))) return;
  B.view.fit(boxes);
}

/* 清掉幽灵层；reason: applied / canceled / superseded / unmounted / stale / failed */
function clear(reason) {
  const prev = cur;
  cur = null;
  if (prev) {
    if (B.ghost) B.ghost.close(prev);
    else if (prev.layer && prev.layer.parentNode) prev.layer.remove();
  }
  if (prev && prev.hooks && typeof prev.hooks.onClosed === 'function') {
    try { prev.hooks.onClosed(reason || 'canceled'); } catch (err) { /* 回调失败不影响清理 */ }
  }
}

function kindOfNode(base) {
  if (base.type === 'file') return B.geo.fileKind(base.ref) === 'note' ? 'note' : 'attachment';
  return 'text';
}

function baseNameOf(ref, fallback) {
  return String(ref || '').split('/').pop() || fallback || '';
}

/* 已有卡 → 预览项：把 update 合并到当前几何上；布局只作用于本轮新卡。 */
function updateItem(base, u) {
  const w = u.w !== undefined ? u.w : base.w;
  const h = u.h !== undefined ? u.h : base.h;
  const x = u.center ? u.center.x - w / 2 : base.x;
  const y = u.center ? u.center.y - h / 2 : base.y;
  const kind = kindOfNode(base);
  const text = kind === 'text' ? (u.text !== undefined ? u.text : (base.text || base.label || '')) : '';
  return { key: 'u:' + base.id, existingId: base.id, type: kind, ref: base.ref || '', text,
    name: kind === 'text' ? '' : baseNameOf(base.ref, base.label),
    x, y, w, h, color: u.color !== undefined ? u.color : (base.color || ''),
    manualSize: u.w !== undefined || u.h !== undefined };
}

function deletePreview(base, d) {
  const kind = kindOfNode(base);
  return { id: base.id, label: d.label || base.label || '卡片', type: kind, ref: base.ref || '',
    text: kind === 'text' ? (base.text || base.label || '') : '',
    name: kind === 'text' ? '' : baseNameOf(base.ref, base.label),
    x: base.x, y: base.y, w: base.w, h: base.h };
}

function edgeDir(e) {
  if (e.toEnd === 'none') return e.fromEnd === 'arrow' ? 'both' : 'none';
  return e.fromEnd === 'arrow' ? 'both' : 'forward';
}

function buildPreview(proposal, st) {
  const cards = proposal.cards || [], edgesRaw = proposal.edges || [];
  const deletesRaw = proposal.deletes || [], updatesRaw = proposal.updates || [];
  const goneCards = new Set(deletesRaw.map((d) => d.id));
  const byUpd = new Map(updatesRaw.map((u) => [u.id, u]));
  const layoutNodes = (st.nodes || []).filter((n) => !goneCards.has(n.id)).map((n) => {
    const u = byUpd.get(n.id);
    if (!u) return n;
    const w = u.w !== undefined ? u.w : n.w, h = u.h !== undefined ? u.h : n.h;
    return Object.assign({}, n, { w, h,
      x: u.center ? u.center.x - w / 2 : n.x, y: u.center ? u.center.y - h / 2 : n.y });
  });
  const items = B.layout.layoutNewCards(cards, edgesRaw, layoutNodes, proposal.layout || 'right');
  const deletes = [];
  for (const d of deletesRaw) {
    const base = (st.nodes || []).find((n) => n.id === d.id);
    if (base) deletes.push(deletePreview(base, d));
  }
  for (const u of updatesRaw) {
    const base = (st.nodes || []).find((n) => n.id === u.id);
    if (base) items.push(updateItem(base, u));
  }
  const edges = edgesRaw.map((e) => ({ from: e.from, to: e.to, dir: e.dir || 'forward',
    label: e.label || '', color: e.color || '' }));
  for (const eu of proposal.edge_updates || []) {
    const base = (st.edges || []).find((x) => x.id === eu.id);
    if (!base) continue;
    edges.push({ existingId: base.id, from: eu.from !== undefined ? eu.from : base.fromNode,
      to: eu.to !== undefined ? eu.to : base.toNode, dir: eu.dir !== undefined ? eu.dir : edgeDir(base),
      label: eu.label !== undefined ? eu.label : (base.label || ''),
      color: eu.color !== undefined ? eu.color : (base.color || '') });
  }
  const edgeDeletes = (proposal.edge_deletes || []).map((d) => ({ id: d.id, name: d.name || '' }));
  return { items, edges, deletes, edgeDeletes };
}

/* 打开一份提案的幽灵预览。hooks.onClosed(reason) 在预览被关闭 / 被替代 / 应用成功时回调。 */
function openPreview(proposal, hooks) {
  const st = stateNow();
  if (!proposal || !st || !core.attId()) return { error: '没有打开的白板，预览无法显示' };
  if (proposal.attId && core.attId() && proposal.attId !== core.attId()) {
    return { error: '这块白板已经关闭或切换，提案失效' };
  }
  clear('superseded');
  const built = buildPreview(proposal, st);
  cur = Object.assign({ id: proposal.id || '', attId: proposal.attId || '', proposal,
    hooks: hooks || {}, layer: null }, built);
  if (B.ghost) B.ghost.open(core, cur);
  ensureVisible();
  return { ok: true, cards: cur.items.length, edges: cur.edges.length };
}

/* 这一批落板时压在撤销栈顶的标记：提案卡「撤销本次提案」按它核对栈顶还是不是这一批。 */
function batchTag(proposal) {
  return 'bp:' + (proposal.attId || '') + ':' + (proposal.id || '');
}

/* 预览里新卡的 key → 真卡 id，并把引用信息挂到新卡节点上；已有卡的修改项跳过。 */
function makeNodes(items) {
  const idByKey = new Map();
  const newNodes = [];
  for (const it of items) {
    if (it.existingId) continue;
    const id = B.geo.uid('n');
    idByKey.set(it.key, id);
    const node = { id, type: it.type === 'text' ? 'text' : 'file',
      x: Math.round(it.x), y: Math.round(it.y), w: Math.round(it.w), h: Math.round(it.h),
      text: it.type === 'text' ? it.text : '', ref: it.ref || '', content: '', color: it.color || '' };
    if (it.type === 'note') { node.nodeId = it.node_id; node.levelNodeId = it.node_id; }
    if (it.type === 'attachment') node.attId = it.att_id;
    newNodes.push(node);
  }
  return { idByKey, newNodes };
}

function newEdge(fromId, toId, dir, label, a, b, color) {
  const edge = B.geo.makeEdge(fromId, toId, B.layout.sideToward(a, b), B.layout.sideToward(b, a));
  edge.fromEnd = dir === 'both' ? 'arrow' : 'none';
  edge.toEnd = dir === 'none' ? 'none' : 'arrow';
  edge.label = label || '';
  edge.color = color || '';
  return edge;
}

function applyEnds(edge, dir) {
  edge.fromEnd = dir === 'both' ? 'arrow' : 'none';
  edge.toEnd = dir === 'none' ? 'none' : 'arrow';
}

function makeEdges(edges, st, idByKey, newNodes, ghostKeys) {
  const byId = new Map(st.nodes.concat(newNodes).map((n) => [n.id, n]));
  const resolve = (ref) => ghostKeys.get(ref) || idByKey.get(ref) || ref;
  const out = [];
  for (const e of edges) {
    const a = byId.get(resolve(e.from)), b = byId.get(resolve(e.to));
    if (a && b) out.push(newEdge(a.id, b.id, e.dir, e.label, a, b, e.color));
  }
  return out;
}

/* 连线端点是不是已经不在板上了（已有卡被删 / 新 key 不在本轮提案里）。 */
function missingEndpoint(st, items, edges) {
  const realIds = new Set(st.nodes.map((n) => n.id));
  const keys = new Set(items.map((it) => it.key));
  for (const e of edges) {
    for (const ref of [e.from, e.to]) if (!keys.has(ref) && !realIds.has(ref)) return true;
  }
  return false;
}

function staleProblem(st, c) {
  for (const it of c.items) if (it.existingId && !st.nodes.some((n) => n.id === it.existingId)) return true;
  for (const d of c.deletes || []) if (!st.nodes.some((n) => n.id === d.id)) return true;
  for (const e of c.edges) if (e.existingId && !st.edges.some((x) => x.id === e.existingId)) return true;
  for (const d of c.edgeDeletes || []) if (!st.edges.some((x) => x.id === d.id)) return true;
  return false;
}

function applyCardEdits(st, items) {
  let count = 0;
  for (const it of items) {
    if (!it.existingId) continue;
    const n = st.nodes.find((x) => x.id === it.existingId);
    if (!n) continue;
    n.x = Math.round(it.x); n.y = Math.round(it.y);
    n.w = Math.round(it.w); n.h = Math.round(it.h);
    if (n.type === 'text' || n.type === 'group') n.text = it.text || '';
    n.color = it.color || '';
    count++;
  }
  return count;
}

function applyEdgeEdits(st, edgeUpdates, refMap) {
  const byId = new Map(st.nodes.map((n) => [n.id, n]));
  let count = 0;
  for (const eu of edgeUpdates) {
    const edge = st.edges.find((x) => x.id === eu.existingId);
    if (!edge) continue;
    const a = byId.get(refMap.get(eu.from) || eu.from), b = byId.get(refMap.get(eu.to) || eu.to);
    if (!a || !b) continue;
    edge.fromNode = a.id; edge.toNode = b.id;
    edge.fromSide = B.layout.sideToward(a, b); edge.toSide = B.layout.sideToward(b, a);
    applyEnds(edge, eu.dir);
    edge.label = eu.label || '';
    edge.color = eu.color || '';
    count++;
  }
  return count;
}

function appliedSummary(n) {
  const parts = [];
  if (n.cards) parts.push('新增 ' + n.cards + ' 张卡');
  if (n.updated) parts.push('修改 ' + n.updated + ' 张卡');
  if (n.deleted) parts.push('删除 ' + n.deleted + ' 张卡');
  if (n.edges) parts.push('新增 ' + n.edges + ' 条连线');
  if (n.updatedEdges) parts.push('修改 ' + n.updatedEdges + ' 条连线');
  if (n.deletedEdges) parts.push('删除 ' + n.deletedEdges + ' 条连线');
  return parts.join(' · ') || '没有变动';
}

function prepareApply(st, c) {
  const { idByKey, newNodes } = makeNodes(c.items);
  const ghostKeys = new Map();
  for (const it of c.items) if (it.existingId) ghostKeys.set(it.key, it.existingId);
  const refMap = new Map([...ghostKeys, ...idByKey]);
  const edgeUpdates = c.edges.filter((e) => e.existingId);
  const newEdges = makeEdges(c.edges.filter((e) => !e.existingId), st, idByKey, newNodes, ghostKeys);
  return { newNodes, refMap, edgeUpdates, newEdges,
    delCards: [...new Set((c.deletes || []).map((d) => d.id))],
    delEdges: new Set((c.edgeDeletes || []).map((d) => d.id)) };
}

function applyToState(st, c, prep) {
  B.actions.snapshot(batchTag(c));            // 整批只压一格撤销，Ctrl+Z / 提案卡按钮一步撤回
  const updated = applyCardEdits(st, c.items);
  const delSet = new Set(prep.delCards);
  for (let i = st.nodes.length - 1; i >= 0; i--) {
    if (delSet.has(st.nodes[i].id)) st.nodes.splice(i, 1);
  }
  const updatedEdgeIds = new Set(prep.edgeUpdates.map((eu) => eu.existingId));
  for (let i = st.edges.length - 1; i >= 0; i--) {
    const e = st.edges[i];
    const incident = !updatedEdgeIds.has(e.id) && (delSet.has(e.fromNode) || delSet.has(e.toNode));
    if (prep.delEdges.has(e.id) || incident) st.edges.splice(i, 1);
  }
  for (const n of prep.newNodes) st.nodes.push(n);
  const updatedEdges = applyEdgeEdits(st, prep.edgeUpdates, prep.refMap);
  for (const e of prep.newEdges) st.edges.push(e);
  return { updated, updatedEdges };
}

/* 确认：按预览当前（含拖动 / 缩放 / 改字 / 连线 / 修改 / 删除后）的结果写进白板状态。 */
function confirmPreview() {
  if (!cur) return { error: '没有待确认的白板提案' };
  const st = stateNow();
  if (!st || (cur.attId && cur.attId !== core.attId())) {
    clear('stale');
    return { error: '白板已关闭或切换，提案失效' };
  }
  if (st.readonly) {
    clear('stale');
    return { error: '白板现在是只读模式，先退出只读再应用' };
  }
  const c = cur;
  if (!c.items.length && !c.edges.length && !(c.deletes || []).length && !(c.edgeDeletes || []).length) {
    return { error: '预览里已经没有卡片或连线了，点「取消」关掉这份提案即可' };
  }
  if (staleProblem(st, c)) {
    clear('stale');
    return { error: '白板已经变了（要改 / 删的卡或线不在了），请让助手重新生成' };
  }
  if (missingEndpoint(st, c.items, c.edges)) {
    clear('stale');
    return { error: '白板已经变了（连线指向的卡片不在了），请让助手重新生成' };
  }
  const prep = prepareApply(st, c);
  clear('applied');
  const changed = applyToState(st, c, prep);
  st.dirty = true;
  if (B.actions.syncLocalRefs) B.actions.syncLocalRefs();
  core.rebuild();
  core.applyView(st.view);
  for (const n of prep.newNodes) {
    if (n.type === 'file' && B.actions.hydrateOne) B.actions.hydrateOne(n, n.nodeId || null);
  }
  if (core.save) core.save();
  const n = { cards: prep.newNodes.length, updated: changed.updated, deleted: prep.delCards.length,
    edges: prep.newEdges.length, updatedEdges: changed.updatedEdges, deletedEdges: prep.delEdges.size };
  G.ui.toast('已应用提案：' + appliedSummary(n) + '（Ctrl+Z 可整批撤销）');
  return Object.assign({ ok: true }, n);
}

function cancelPreview() {
  if (!cur) return { ok: true };
  clear('canceled');
  return { ok: true };
}

/* 提案卡上的「撤销本次提案」：只有当前白板还是原来那块、且撤销栈顶仍是这一批时才允许；
   之后用户又改过白板就拒绝，让用户用画布撤销键逐步退回，不越权撤掉后来的改动。 */
function undoApplied(attId, tag) {
  const st = stateNow();
  if (!st || !core || !core.attId()) return { error: '请先打开应用这份提案的那块白板再撤销' };
  if (attId && core.attId() !== attId) return { error: '当前打开的不是那块白板，先切回原白板再撤销' };
  if (st.readonly) return { error: '白板现在是只读模式，无法撤销' };
  if (!tag || B.actions.undoTag() !== tag) {
    return { error: '白板之后又有新的改动，请用画布右侧的撤销键逐步退回' };
  }
  B.actions.run('undo');
  if (core.save) core.save();
  return { ok: true };
}

/* 真实卡片被拖动 / 重建后，幽灵连线的端点要跟着走（只重画连线与工具条 / 源标记，不动幽灵卡）。 */
function refresh() {
  if (cur && B.ghost) B.ghost.refresh(cur);
}

/* 给 wb-interact：从真卡挂点拖线时命中幽灵卡 / 真卡，命中幽灵卡后连进预览模型。 */
function hitGhostTarget(pt, k) {
  return cur && B.ghost ? B.ghost.hitGhostTarget(cur, pt, k) : null;
}

function connectFromReal(fromId, fromSide, key, toSide) {
  if (cur && B.ghost) B.ghost.connectFromReal(cur, fromId, key, fromSide, toSide);
}

B.ai = { bind, openPreview, confirm: confirmPreview, cancel: cancelPreview, clear, refresh,
  undoApplied, tagOf: batchTag, hitGhostTarget, connectFromReal,
  active: () => !!cur, previewId: () => (cur ? cur.id : '') };
G.wbAi = B.ai;               // wb-interact 用的别名（真卡拖线连幽灵卡 / 拖完真卡刷新幽灵线）
})(window.Garden);