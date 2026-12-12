/* 白板数据层：JSON Canvas 1.0 ↔ 内部状态，外加纯几何算法（无 DOM）。
   内部形状沿用 demo（w/h/ref/content），序列化时换回 width/height/file/text。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const SIDES = ['top', 'right', 'bottom', 'left'];
const MIN_W = 160, MIN_H = 64;
const SNAP = 24, LOCK = 3, PORT_R = 18, EDGE_R = 9, CORNER_R = 12, OUTER = 10;
let seq = 0;

function uid(prefix) {
  seq += 1;
  return prefix + '_' + Date.now().toString(36) + '_' + seq;
}

function makeNode(type, x, y, text, ref, content) {
  return { id: uid('n'), type: type || 'text', x, y, w: 240, h: 100,
    text: text || '', ref: ref || '', content: content || '', color: '' };
}

function makeEdge(fromNode, toNode, fromSide, toSide) {
  // JSON Canvas 默认 toEnd=arrow、fromEnd=none：新连线保持原来的单箭头手感。
  return { id: uid('e'), fromNode, toNode, fromSide, toSide,
    fromEnd: 'none', toEnd: 'arrow', color: '', label: '' };
}

function fileKind(ref) {
  if (!ref) return null;
  if (/\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(ref)) return 'image';
  if (/\.(mp4|webm|mov|avi|mkv)$/i.test(ref)) return 'video';
  if (/\.md$/i.test(ref)) return 'note';
  if (/\./.test(ref.split('/').pop())) return 'file';
  return null;
}

function fileLabel(ref) {
  const m = /\.([a-z0-9]+)$/i.exec(ref || '');
  return m ? m[1].toUpperCase() : '';
}

/* 读：JSON Canvas → 内部状态。未知字段忽略，坏节点跳过，不让一张坏卡毁掉整板。 */
function parseCanvas(text) {
  let raw;
  try { raw = JSON.parse(text || '{}'); } catch (_) { raw = {}; }
  const rawNodes = Array.isArray(raw.nodes) ? raw.nodes : [];
  const rawEdges = Array.isArray(raw.edges) ? raw.edges : [];
  const nodes = rawNodes.filter((n) =>
    n && typeof n.id === 'string' && Number.isFinite(n.x) && Number.isFinite(n.y)).map((n) => {
    const isFile = n.type === 'file';
    const isGroup = n.type === 'group';
    const isLink = n.type === 'link';
    return {
      id: n.id, type: isFile ? 'file' : isGroup ? 'group' : isLink ? 'web' : 'text',
      x: n.x, y: n.y,
      w: Number.isFinite(n.width) ? Math.max(MIN_W, n.width) : 240,
      h: Number.isFinite(n.height) ? Math.max(MIN_H, n.height) : 100,
      // group 的标题在规范里叫 label，不是 text；读的时候两个都认，写的时候按规范写回
      text: isFile || isLink ? '' : (typeof n.text === 'string' ? n.text
        : typeof n.label === 'string' ? n.label : ''),
      ref: isFile ? (n.file || '') : isLink ? (n.url || '') : '',
      content: '', color: n.color || '',
    };
  });
  const ids = new Set(nodes.map((n) => n.id));
  const edges = rawEdges.filter((e) =>
    e && ids.has(e.fromNode) && ids.has(e.toNode)).map((e) => ({
    id: typeof e.id === 'string' ? e.id : uid('e'),
    fromNode: e.fromNode, toNode: e.toNode,
    fromSide: SIDES.includes(e.fromSide) ? e.fromSide : 'right',
    toSide: SIDES.includes(e.toSide) ? e.toSide : 'left',
    // 规范里只有 toEnd 默认是 arrow；无方向必须显式写 toEnd:none，双向补 fromEnd:arrow。
    fromEnd: e.fromEnd === 'arrow' ? 'arrow' : 'none',
    toEnd: e.toEnd === 'none' ? 'none' : 'arrow',
    color: typeof e.color === 'string' ? e.color : '',
    label: typeof e.label === 'string' ? e.label : '',
  }));
  return { nodes, edges, view: { x: 0, y: 0, k: 1 }, sel: null, selEdge: null, grid: false,
    snap: true, readonly: false, dirty: false,
    // 读入时被丢掉的坏记录：内存里已经看不见它们，观察层只能靠这个计数如实上报
    dropped: { nodes: rawNodes.length - nodes.length,
      edges: rawEdges.length - edges.length } };
}

/* 写：内部状态 → JSON Canvas 1.0。视口不持久化（与 Obsidian 一致）。 */
function serializeCanvas(state) {
  const nodes = state.nodes.map((n) => {
    const out = { id: n.id, type: n.type, x: Math.round(n.x), y: Math.round(n.y),
      width: Math.round(n.w), height: Math.round(n.h) };
    if (n.type === 'file') out.file = n.ref;
    else if (n.type === 'web') { out.type = 'link'; out.url = n.ref; }
    else if (n.type === 'group') out.label = n.text;   // 规范里分组标题是 label
    else out.text = n.text;
    if (n.color) out.color = n.color;
    return out;
  });
  const edges = state.edges.map((e) => {
    const out = { id: e.id, fromNode: e.fromNode, fromSide: e.fromSide,
      toNode: e.toNode, toSide: e.toSide };
    if (e.fromEnd === 'arrow') out.fromEnd = 'arrow';
    if (e.toEnd === 'none') out.toEnd = 'none';
    if (e.color) out.color = e.color;
    if (e.label) out.label = e.label;
    return out;
  });
  return JSON.stringify({ nodes, edges }, null, 2);
}

function anchor(n, side) {
  if (side === 'top') return { x: n.x + n.w / 2, y: n.y };
  if (side === 'right') return { x: n.x + n.w, y: n.y + n.h / 2 };
  if (side === 'bottom') return { x: n.x + n.w / 2, y: n.y + n.h };
  return { x: n.x, y: n.y + n.h / 2 };
}

function outward(p, side, dist) {
  if (side === 'top') return { x: p.x, y: p.y - dist };
  if (side === 'right') return { x: p.x + dist, y: p.y };
  if (side === 'bottom') return { x: p.x, y: p.y + dist };
  return { x: p.x - dist, y: p.y };
}

function bezier(a, sa, b, sb) {
  const p = anchor(a, sa), q = anchor(b, sb);
  const len = Math.hypot(q.x - p.x, q.y - p.y);
  const d = Math.max(48, Math.min(200, len * 0.45));
  const c1 = outward(p, sa, d), c2 = outward(q, sb, d);
  // 三次贝塞尔 t=0.5：连线标签、工具条都锚在这点，拖动时跟着曲线走。
  const mid = { x: (p.x + 3 * c1.x + 3 * c2.x + q.x) / 8,
    y: (p.y + 3 * c1.y + 3 * c2.y + q.y) / 8 };
  return { p, q, c1, c2, mid, d: 'M' + p.x + ',' + p.y + ' C' + c1.x + ',' + c1.y + ' ' + c2.x + ',' + c2.y + ' ' + q.x + ',' + q.y };
}

function nearestSide(n, pt) {
  let best = 'left', dist = Infinity;
  for (const side of SIDES) {
    const a = anchor(n, side), d = Math.hypot(a.x - pt.x, a.y - pt.y);
    if (d < dist) { dist = d; best = side; }
  }
  return best;
}

function distToRect(n, pt) {
  const dx = Math.max(n.x - pt.x, 0, pt.x - n.x - n.w);
  const dy = Math.max(n.y - pt.y, 0, pt.y - n.y - n.h);
  return Math.hypot(dx, dy);
}

function zoneOf(n, l, r, t, b, pt, pr, er, cr, out) {
  const hit = { node: n, zone: 'move', dir: null };
  for (const pair of [['nw', l, t], ['ne', r, t], ['sw', l, b], ['se', r, b]]) {
    if (pair[1] >= -out && pair[1] <= cr && pair[2] >= -out && pair[2] <= cr) {
      hit.zone = 'corner'; hit.dir = pair[0]; return hit;
    }
  }
  for (const side of SIDES) {
    if (Math.hypot(anchor(n, side).x - pt.x, anchor(n, side).y - pt.y) <= pr) {
      hit.zone = 'port'; hit.dir = side; return hit;
    }
  }
  const hz = l >= -out && l <= er ? 'left' : r >= -out && r <= er ? 'right' : null;
  const vt = t >= -out && t <= er ? 'top' : b >= -out && b <= er ? 'bottom' : null;
  if (hz || vt) {
    const dh = hz === 'left' ? l : hz === 'right' ? r : Infinity;
    const dv = vt === 'top' ? t : vt === 'bottom' ? b : Infinity;
    hit.zone = 'edge'; hit.dir = dh <= dv ? hz : vt;
  }
  return hit;
}

/* 统一命中：角 > 挂点 > 边框 > 卡内；阈值按 1/k 换算，缩放后手感一致。
   分组只认边框/角（拖它得抓边）——否则一张大分组会把里面所有卡片的点击全吃掉。 */
function hitTest(nodes, pt, k) {
  const pr = PORT_R / k, er = EDGE_R / k, cr = CORNER_R / k, out = OUTER / k;
  let best = null;
  for (let i = nodes.length - 1; i >= 0; i -= 1) {
    const n = nodes[i];
    const l = pt.x - n.x, r = n.x + n.w - pt.x;
    const t = pt.y - n.y, b = n.y + n.h - pt.y;
    if (l < -out || r < -out || t < -out || b < -out) continue;
    const hit = zoneOf(n, l, r, t, b, pt, pr, er, cr, out);
    if (n.type === 'group' && hit.zone === 'move') continue;
    if (l >= 0 && r >= 0 && t >= 0 && b >= 0) return hit;
    if (!best || distToRect(n, pt) < distToRect(best.node, pt)) best = hit;
  }
  return best;
}

function candidates(nodes, selfId, axis) {
  const out = [];
  for (const n of nodes) {
    if (n.id === selfId) continue;
    if (axis === 'x') out.push({ v: n.x, ref: n }, { v: n.x + n.w / 2, ref: n }, { v: n.x + n.w, ref: n });
    else out.push({ v: n.y, ref: n }, { v: n.y + n.h / 2, ref: n }, { v: n.y + n.h, ref: n });
  }
  return out;
}

/* 阻尼：靠近渐变牵引，LOCK 内硬吸附 */
function magnetic(value, size, lines) {
  const mine = [value, value + size / 2, value + size];
  let best = null;
  for (const line of lines) for (const v of mine) {
    const d = Math.abs(line.v - v);
    if (d < SNAP && (!best || d < best.d)) best = { d, delta: line.v - v, line };
  }
  if (!best) return { value, guide: null };
  const t = 1 - best.d / SNAP;
  const blend = best.d <= LOCK ? 1 : 0.12 + 0.88 * t * t;
  return { value: value + best.delta * blend, guide: best.d <= LOCK ? best.line : null };
}

/* 附件改名 / 移动后，把内存里指向旧路径的 `file` 卡换成新路径（就地改）。
   返回改过的卡（调用方据此重新水合缩略图）。整条全等、大小写不敏感，
   与后端 `canvas_paths::rewrite_refs` 同口径——不吃子串（`图.png.old` 不许被改）。 */
function relinkCards(nodes, oldRef, newRef) {
  const changed = [];
  if (!oldRef || !newRef || oldRef === newRef) return changed;
  const from = String(oldRef).replace(/\\/g, '/').toLowerCase();
  for (const n of nodes || []) {
    if (!n || n.type !== 'file' || !n.ref) continue;
    if (n.ref.replace(/\\/g, '/').toLowerCase() !== from) continue;
    n.ref = newRef;
    n.thumbId = '';                 // 路径变了，旧缩略图地址（按 id 取的缓存地址）别再留着
    n.thumbUrl = '';
    changed.push(n);
  }
  return changed;
}

/* 缩放几何：dirs 决定哪几条边跟指针走，对边钉住不动；被拖的那条边在 lines 上吸附
   （与移动同一套 `magnetic`，所以阻尼手感一致）。lines 是 `candidates()` 的结果，
   调用方须排除自己。返回新盒子与吸到的参考线，纯几何、不碰 state。 */
function resizeBox(box, dirs, delta, lines) {
  const { x, y, w, h } = box;
  const right = x + w, bottom = y + h, dx = delta.dx || 0, dy = delta.dy || 0;
  const lx = (lines && lines.x) || [], ly = (lines && lines.y) || [];
  const out = { x, y, w, h, guides: [] };
  const note = (axis, edge, r) => {
    if (r.guide && Math.abs(r.value - edge) < 0.01) out.guides.push({ axis, v: r.guide.v });
  };
  if (dirs.includes('e')) {
    const r = magnetic(right + dx, 0, lx);
    out.w = Math.max(MIN_W, r.value - out.x);
    note('x', out.x + out.w, r);
  } else if (dirs.includes('w')) {
    const r = magnetic(x + dx, 0, lx);
    out.x = Math.min(r.value, right - MIN_W);
    out.w = right - out.x;
    note('x', out.x, r);
  }
  if (dirs.includes('s')) {
    const r = magnetic(bottom + dy, 0, ly);
    out.h = Math.max(MIN_H, r.value - out.y);
    note('y', out.y + out.h, r);
  } else if (dirs.includes('n')) {
    const r = magnetic(y + dy, 0, ly);
    out.y = Math.min(r.value, bottom - MIN_H);
    out.h = bottom - out.y;
    note('y', out.y, r);
  }
  return out;
}

B.geo = { SIDES, MIN_W, MIN_H, uid, makeNode, makeEdge, parseCanvas, serializeCanvas,
  fileKind, fileLabel, anchor, outward, bezier, nearestSide, hitTest, candidates, magnetic,
  relinkCards, resizeBox };
})(window.Garden);
