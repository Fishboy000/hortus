/* 白板只读观察层：把内存里的画布压成一份「给 AI 看」的快照。
   与 actions / render 分离：这里只读 state，不 rebuild、不写盘、不进撤销栈，
   纯函数（除按 attId 缓存上一份用于 since 差量），改动不会影响用户看到的画布。

   口径三条（写进 tool_guides，模型照此回答）：
   1. 方向报 dir（forward / both / none，由 fromEnd·toEnd 折算），不是 from/to；
   2. 连线没有语义类型，只有 label；关系含义不能从几何推出来；
   3. 分组是矩形包含的派生关系，不是 edge，标 derived。
*/
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const TEXT_MAX = 300;          // 单卡正文上限：够定位，不够让模型整板灌上下文
const LABEL_MAX = 20;          // 摘要里的首行长度
const MAX_CARDS = 300;
const PAYLOAD_MAX = 200000;    // 整份快照的字符上限（WS 与后端都按这个量级防）

const last = new Map();        // attId -> { rev, cards: Map, edges: Map }

function clip(s, n) {
  const text = String(s === null || s === undefined ? '' : s);
  return text.length <= n ? text : text.slice(0, n - 1) + '…';
}

function firstLine(s) {
  return clip(String(s || '').split('\n')[0].trim(), LABEL_MAX);
}

function baseName(ref) {
  return String(ref || '').split('/').pop();
}

function cardLabel(n) {
  if (n.type === 'file') return clip(baseName(n.ref) || '引用卡', LABEL_MAX);
  return firstLine(n.text) || (n.type === 'group' ? '分组' : '文本卡');
}

/* 方向口径与 wb-edge-edit.directionOf 一致：both / none / forward。 */
function dirOf(e) {
  if (e.fromEnd === 'arrow') return 'both';
  return e.toEnd === 'none' ? 'none' : 'forward';
}

/* 引用是否还成立：笔记走路径 → id → 内存树；附件只有后端给过 id 才算认过。 */
function resolveCard(n) {
  if (!n.ref) return { resolved: 'n/a', reason: '' };
  const kind = B.geo.fileKind(n.ref);
  if (kind === 'note') {
    // 树还没拉下来时所有路径都认不出——这时报 missing 就是假断链，只能标「未核对」
    const tree = G.store && G.store.get ? G.store.get().tree : null;
    if (!tree || !tree.length) {
      return { resolved: 'unresolved', reason: '节点树还没加载' };
    }
    const res = B.locate && B.locate.noteResolve
      ? B.locate.noteResolve(n.ref)
      : { id: n.nodeId || null, state: n.nodeId ? 'ok' : 'missing' };
    const id = n.nodeId || res.id;
    const node = id && G.store && G.store.nodeOf ? G.store.nodeOf(id) : null;
    if (!node) {
      return { resolved: res.state === 'ambiguous' ? 'ambiguous' : 'missing',
        reason: res.state === 'ambiguous' ? '同名多篇，路径认不准' : '目标节点不在了' };
    }
    return { resolved: 'ok', nodeId: node.id };
  }
  if (n.attId || n.thumbId) return { resolved: 'ok', attId: n.attId || n.thumbId };
  return { resolved: 'unresolved', reason: '附件未解析（需后端核对）' };
}

/* 卡片签名：只用于 rev 与差量，不参与回答。 */
function sig(n) {
  return [n.id, n.type, Math.round(n.x), Math.round(n.y), Math.round(n.w),
    Math.round(n.h), n.text || '', n.ref || '', n.color || ''].join('|');
}

function edgeSig(e) {
  return [e.id, e.fromNode, e.toNode, e.fromEnd || '', e.toEnd || '',
    e.label || '', e.color || ''].join('|');
}

/* 视口不参与 rev：平移缩放不算「板子变了」。 */
function revOf(state) {
  let text = '';
  for (const n of state.nodes) text += sig(n) + ';';
  for (const e of state.edges) text += edgeSig(e) + ';';
  let h = 5381;
  for (let i = 0; i < text.length; i += 1) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
  return h.toString(36);
}

function degrees(state) {
  const deg = new Map();
  for (const n of state.nodes) deg.set(n.id, 0);
  for (const e of state.edges) {
    if (deg.has(e.fromNode)) deg.set(e.fromNode, deg.get(e.fromNode) + 1);
    if (deg.has(e.toNode)) deg.set(e.toNode, deg.get(e.toNode) + 1);
  }
  return deg;
}

/* 分组不是 edge：按矩形包含算，谁的中心落在框里就算谁的成员（可同时属于两个分组）。 */
function groupsOf(state, deg) {
  const groups = [];
  for (const g of state.nodes) {
    if (g.type !== 'group') continue;
    const ids = [];
    for (const n of state.nodes) {
      if (n.id === g.id || n.type === 'group') continue;
      const cx = n.x + n.w / 2, cy = n.y + n.h / 2;
      if (cx >= g.x && cx <= g.x + g.w && cy >= g.y && cy <= g.y + g.h) ids.push(n.id);
    }
    groups.push({ id: g.id, label: firstLine(g.text) || '分组', ids, derived: true });
    deg.set(g.id, deg.get(g.id) || 0);
  }
  return groups;
}

function stats(state, drops) {
  let directed = 0, bidirectional = 0, undirected = 0;
  for (const e of state.edges) {
    const d = dirOf(e);
    if (d === 'both') bidirectional += 1;
    else if (d === 'none') undirected += 1;
    else directed += 1;
  }
  return { cards: state.nodes.length, edges: state.edges.length,
    directed, bidirectional, undirected,
    dropped: drops.edges || 0, dropped_nodes: drops.nodes || 0 };
}

/* 快照本体。drops 是 parseCanvas 记的「读入时被丢掉多少」，必须原样带出去：
   内存里没有断头线，只有这个计数能证明文件里有过。 */
function snapshot(state, meta, opts) {
  const o = opts || {};
  const deg = degrees(state);
  const groups = groupsOf(state, deg);
  const cards = [];
  let broken = 0;
  for (const n of state.nodes.slice(0, MAX_CARDS)) {
    const link = resolveCard(n);
    if (link.resolved === 'missing' || link.resolved === 'ambiguous') broken += 1;
    cards.push({ id: n.id, type: n.type, label: cardLabel(n),
      x: Math.round(n.x), y: Math.round(n.y),
      w: Math.round(n.w), h: Math.round(n.h),
      text: n.type === 'file' ? '' : clip(n.text || '', TEXT_MAX),
      ref: n.ref || '', nodeId: link.nodeId || n.nodeId || null,
      attId: link.attId || n.attId || n.thumbId || null,
      resolved: link.resolved, reason: link.reason || '',
      deg: deg.get(n.id) || 0 });
  }
  const edges = state.edges.slice(0, MAX_CARDS * 3).map((e) => (
    { id: e.id, f: e.fromNode, t: e.toNode, dir: dirOf(e), label: clip(e.label || '', 40) }));
  const out = { v: 1, rev: revOf(state),
    attId: meta.attId || '', name: meta.name || '', nodeId: meta.nodeId || null,
    viewport: meta.viewport || null,
    dirty: !!state.dirty, readonly: !!state.readonly,
    counts: Object.assign(stats(state, state.dropped || {}), { broken, groups: groups.length }),
    cards, edges, groups,
    cards_omitted: Math.max(0, state.nodes.length - MAX_CARDS) };
  let text = JSON.stringify(out);
  while (text.length > PAYLOAD_MAX) {
    for (const c of out.cards) c.text = c.text.slice(0, Math.floor(c.text.length / 2));
    text = JSON.stringify(out);
    if (out.cards.every((c) => !c.text)) break;
  }
  return out;
}

/* 差量：同一块板上一次快照与本轮的差别。模型看到 rev 没变就该复用上一份。
   对快照里的卡片本身签名（几何 + 文本 + 引用状态），不拿内部 state 对象比。 */
function cardSig(c) {
  return [c.id, c.type, c.x, c.y, c.w, c.h, c.text, c.ref, c.resolved].join('|');
}

function edgeKey(e) {
  return e.f + '>' + e.t + '#' + e.dir + '#' + e.label;
}

function diffOf(snap, prev) {
  if (!prev) return null;
  const byId = new Map(prev.cards.map((c) => [c.id, cardSig(c)]));
  const edgeKeys = new Set(prev.edges.map(edgeKey));
  const added = [], removed = [], changed = [];
  for (const c of snap.cards) {
    if (!byId.has(c.id)) added.push(c.id);
    else if (byId.get(c.id) !== cardSig(c)) changed.push(c.id);
  }
  for (const id of byId.keys()) if (!snap.cards.some((c) => c.id === id)) removed.push(id);
  const nowKeys = new Set(snap.edges.map(edgeKey));
  let edges_added = 0, edges_removed = 0;
  for (const key of nowKeys) if (!edgeKeys.has(key)) edges_added += 1;
  for (const key of edgeKeys) if (!nowKeys.has(key)) edges_removed += 1;
  return { added, removed, changed, edges_added, edges_removed };
}

function remember(meta, snap) {
  if (!meta || !meta.attId) return;
  last.set(meta.attId, { rev: snap.rev, cards: snap.cards, edges: snap.edges });
}

/* 给 AI 的入口：板子没开就返回 null，别让每轮都白付一段提示词。
   opts.since 与上一份 rev 相同 → 只回一行 unchanged；opts.diff 才带差量明细。 */
function payload(state, meta, opts) {
  if (!state) return null;
  const o = opts || {};
  const snap = snapshot(state, meta, o);
  const prev = meta && meta.attId ? last.get(meta.attId) : null;
  if (o.since && prev && prev.rev === snap.rev) {
    return { v: 1, rev: snap.rev, attId: meta.attId, unchanged: true };
  }
  const diff = (o.since || o.diff) ? diffOf(snap, prev) : null;
  remember(meta, snap);
  return diff ? Object.assign(snap, { diff }) : snap;
}

/* 一行摘要：常驻状态块只吃这一行（不塞卡片正文）。 */
function brief(state, meta) {
  if (!state) return '';
  const s = stats(state, state.dropped || {});
  const parts = [`白板「${meta && meta.name ? meta.name : '未命名'}」`,
    `${s.cards} 张卡 / ${s.edges} 条连线`,
    `单向 ${s.directed} · 双向 ${s.bidirectional} · 无向 ${s.undirected}`];
  let broken = 0;
  for (const n of state.nodes) {
    const link = resolveCard(n);
    if (link.resolved === 'missing' || link.resolved === 'ambiguous') broken += 1;
  }
  if (broken) parts.push(`引用断了 ${broken} 张`);
  const deg = degrees(state);
  const isolated = state.nodes.filter((n) => n.type !== 'group' && !deg.get(n.id));
  if (isolated.length) parts.push(`孤立 ${isolated.length} 张`);
  if (s.dropped) parts.push(`读入时丢掉 ${s.dropped} 条线`);
  if (state.dirty) parts.push('有未存盘改动');
  if (state.readonly) parts.push('只读模式');
  return parts.join(' · ');
}

B.observe = { snapshot, payload, brief, revOf, diffOf };
})(window.Garden);
