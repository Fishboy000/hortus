/* 白板 AI 提案的排版求解（纯几何，无 DOM / 无状态）。
   模型给的 center 是「期望的几何中心」→ 先按内容估尺寸再以中心落盒；没给坐标的卡
   按边成树（默认向右 / 用户说向下就 down）自动补齐；最后做防重叠推挤与对齐吸附。
   保底原则：模型给得准是锦上添花，给得糙也排得整齐；结果确定、可单测。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const SNAP = 24, LOCK = 12, PAD = 24, LAYER = 72;
const MIN_W = 160, MIN_H = 64, MAX_H = 360, MAX_ROUNDS = 80;

function isNum(v) { return typeof v === 'number' && Number.isFinite(v); }

function charPx(ch) {
  return /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]/.test(ch) ? 13.5 : 7.4;
}

function linePx(line) {
  let w = 0;
  for (const ch of String(line)) w += charPx(ch);
  return w;
}

/* 文本卡尺寸估算：宽度按最长行分档，高度按可用宽度折行 * 行高 1.6 估算，夹在上下限里。 */
function textSize(text) {
  const lines = String(text || '').split('\n');
  let longest = 0;
  for (const line of lines) longest = Math.max(longest, linePx(line));
  let w = 240;
  if (longest <= 135 && lines.length <= 2) w = 180;
  else if (longest <= 230) w = 220;
  else if (longest > 520 || lines.length > 6) w = 300;
  const usable = Math.max(60, w - 32);
  let rows = 0;
  for (const line of lines) rows += Math.max(1, Math.ceil(linePx(line) / usable));
  const h = Math.max(MIN_H, Math.min(MAX_H, Math.round(28 + rows * 21.6)));
  return { w, h };
}

function estimateSize(card) {
  if (card.type === 'text') return textSize(card.text);
  if (card.type === 'note') return { w: 240, h: 120 };
  const kind = B.geo && B.geo.fileKind ? B.geo.fileKind(card.ref) : null;
  return { w: 240, h: kind === 'image' || kind === 'video' ? 160 : 100 };
}

function centerOf(box) { return { x: box.x + box.w / 2, y: box.y + box.h / 2 }; }

function boxesOf(nodes) {
  const out = [];
  for (const n of nodes || []) {
    if (!n || n.type === 'group') continue;   // 分组是背景容器，新卡可以落在里面
    if (!isNum(n.x) || !isNum(n.y) || !isNum(n.w) || !isNum(n.h)) continue;
    out.push({ x: n.x, y: n.y, w: n.w, h: n.h });
  }
  return out;
}

/* 一组盒子的中心线候选（x / y 轴各三条：左中右 / 上中下），用来吸附对齐。 */
function linesOf(boxes, axis) {
  const out = [];
  for (const b of boxes) {
    if (axis === 'x') out.push(b.x, b.x + b.w / 2, b.x + b.w);
    else out.push(b.y, b.y + b.h / 2, b.y + b.h);
  }
  return out;
}

function snapAxis(value, size, lines) {
  const mine = [value, value + size / 2, value + size];
  let best = null;
  for (const line of lines) for (const v of mine) {
    const d = Math.abs(line - v);
    if (d <= LOCK && (!best || d < best.d)) best = { d, delta: line - v };
  }
  return best ? value + best.delta : null;
}

/* 把 a 推离 b（两者重叠 / 间距不足 PAD 时沿最小位移轴推开）；返回有没有动过。 */
function pushApart(a, b) {
  const needX = (a.w + b.w) / 2 + PAD, needY = (a.h + b.h) / 2 + PAD;
  const ac = centerOf(a), bc = centerOf(b);
  const dx = ac.x - bc.x, dy = ac.y - bc.y;
  if (Math.abs(dx) >= needX || Math.abs(dy) >= needY) return false;
  const sx = needX - Math.abs(dx), sy = needY - Math.abs(dy);
  if (sx <= sy) a.x += (dx >= 0 ? 1 : -1) * sx;
  else a.y += (dy >= 0 ? 1 : -1) * sy;
  return true;
}

function resolveOverlaps(items, existing) {
  for (let round = 0; round < MAX_ROUNDS; round += 1) {
    let moved = false;
    for (let i = 0; i < items.length; i += 1) {
      const it = items[i];
      for (const b of existing) if (pushApart(it, b)) moved = true;
      for (let j = 0; j < i; j += 1) if (pushApart(it, items[j])) moved = true;
    }
    if (!moved) return;
  }
}

function snapAll(items, existing) {
  for (const it of items) {
    const others = existing.concat(items.filter((o) => o !== it));
    const nx = snapAxis(it.x, it.w, linesOf(others, 'x'));
    const ny = snapAxis(it.y, it.h, linesOf(others, 'y'));
    if (nx !== null) it.x = nx;
    if (ny !== null) it.y = ny;
  }
}

/* 两个盒子之间连线该从哪条边出发：朝对方中心最近的那条边。 */
function sideToward(a, b) {
  const ac = centerOf(a), bc = centerOf(b);
  const dx = bc.x - ac.x, dy = bc.y - ac.y;
  if (Math.abs(dx) >= Math.abs(dy)) return dx >= 0 ? 'right' : 'left';
  return dy >= 0 ? 'bottom' : 'top';
}

/* 按连接关系把没坐标的新卡排到父卡旁边（right：子节点在右、纵向排列；down：下方横排）。 */
function placeChildren(parent, list, right) {
  const n = list.length;
  if (right) {
    let total = 0;
    for (const ch of list) total += ch.h;
    total += PAD * (n - 1);
    const pc = centerOf(parent);
    let y = pc.y - total / 2;
    for (const ch of list) {
      ch.x = parent.x + parent.w + LAYER;
      ch.y = y;
      y += ch.h + PAD;
    }
  } else {
    let total = 0;
    for (const ch of list) total += ch.w;
    total += PAD * (n - 1);
    const pc = centerOf(parent);
    let x = pc.x - total / 2;
    for (const ch of list) {
      ch.x = x;
      ch.y = parent.y + parent.h + LAYER;
      x += ch.w + PAD;
    }
  }
}

function placeRelative(item, anchorBox, right, below) {
  if (right) {
    item.x = anchorBox.x + anchorBox.w + LAYER;
    item.y = anchorBox.y + anchorBox.h / 2 - item.h / 2;
  } else {
    item.x = anchorBox.x + anchorBox.w / 2 - item.w / 2;
    item.y = anchorBox.y + anchorBox.h + LAYER;
  }
  if (below) item.y += below;
}

/* 新卡按边成树：parentOf / kids 认本轮 key 之间的边；已有卡 → 新卡的边记成锚点。 */
function linkGraph(list, edges, realBox) {
  const byKey = new Map(list.map((it) => [it.key, it]));
  const kids = new Map(), parentOf = new Map(), anchorOf = new Map();
  for (const e of edges || []) {
    const inFrom = byKey.has(e.from), inTo = byKey.has(e.to);
    if (inFrom && inTo) {
      if (e.from === e.to || parentOf.has(e.to) || parentOf.has(e.from)) continue;
      parentOf.set(e.to, e.from);
      if (!kids.has(e.from)) kids.set(e.from, []);
      kids.get(e.from).push(e.to);
    } else if (!inFrom && inTo && realBox.has(e.from) && !anchorOf.has(e.to)) {
      anchorOf.set(e.to, e.from);
    }
  }
  return { byKey, kids, parentOf, anchorOf };
}

/* 没有坐标的根：已有内容 → 落在其右侧空白区自上而下；空板 → 第一张根中心放世界原点。 */
function fallbackPlacer(existingBoxes) {
  const maxX = existingBoxes.reduce((m, b) => Math.max(m, b.x + b.w), -Infinity);
  const minY = existingBoxes.reduce((m, b) => Math.min(m, b.y), Infinity);
  const anchorX = existingBoxes.length ? maxX + LAYER + 120 : null;
  let stackBottom = null;
  return (it) => {
    it.x = anchorX !== null ? anchorX : -Math.round(it.w / 2);
    if (anchorX !== null) {
      it.y = stackBottom === null ? (isFinite(minY) ? minY : 0) : stackBottom + PAD + 40;
    } else if (stackBottom === null) {
      it.y = -Math.round(it.h / 2);
    } else {
      it.y = stackBottom + PAD + 40;
    }
    stackBottom = it.y + it.h;
  };
}

/* 先摆根（显式坐标 / 已有卡锚点 / 空白区），再逐层铺开子节点；环与孤儿补成新根。 */
function placeAll(list, graph, realBox, right, existingBoxes) {
  const { byKey, kids, parentOf, anchorOf } = graph;
  const queue = [], queued = new Set();
  const enqueue = (node) => {
    if (!node || queued.has(node.key)) return;
    queued.add(node.key);
    queue.push(node);
  };
  const spread = (it) => {
    const ids = kids.get(it.key) || [];
    const unplaced = ids.map((k) => byKey.get(k)).filter((ch) => ch && !ch.placed);
    if (unplaced.length) placeChildren(it, unplaced, right);
    for (const ch of ids) {
      const node = byKey.get(ch);
      if (node && !node.placed) node.placed = true;
      enqueue(node);
    }
  };
  const fallback = fallbackPlacer(existingBoxes);
  for (const root of list.filter((it) => !parentOf.has(it.key))) {
    if (!root.placed) {
      const anchor = anchorOf.get(root.key);
      if (anchor) placeRelative(root, realBox.get(anchor), right, 0);
      else fallback(root);
      root.placed = true;
    }
    enqueue(root);
  }
  while (queue.length) spread(queue.shift());
  for (const it of list) {
    if (it.placed) continue;
    fallback(it);
    it.placed = true;
    enqueue(it);
    while (queue.length) spread(queue.shift());
  }
}

/* 主入口：返回带 x/y/w/h 的卡片数组（顺序与入参一致）。
   cards: board_proposal.cards；edges: board_proposal.edges；existing: state.nodes；dir: right|down */
function layoutNewCards(cards, edges, existing, dir) {
  const right = dir !== 'down';
  const list = (cards || []).map((c) => {
    const s = estimateSize(c);
    const ctr = c.center && isNum(c.center.x) && isNum(c.center.y) ? c.center : null;
    return Object.assign({}, c, {
      w: s.w, h: s.h,
      x: ctr ? ctr.x - s.w / 2 : 0, y: ctr ? ctr.y - s.h / 2 : 0,
      hasCenter: !!ctr, placed: !!ctr,
    });
  });
  const existingBoxes = boxesOf(existing);
  const realBox = new Map();
  for (const n of existing || []) if (n && n.id) realBox.set(n.id, n);
  placeAll(list, linkGraph(list, edges, realBox), realBox, right, existingBoxes);
  resolveOverlaps(list, existingBoxes);
  snapAll(list, existingBoxes);
  resolveOverlaps(list, existingBoxes);
  for (const it of list) { it.x = Math.round(it.x); it.y = Math.round(it.y); }
  return list;
}

/* 拖动预览卡时的吸附：对 x / y 分别找其他盒子（已有卡 + 其他预览卡）的中心线。 */
function snapBox(box, others) {
  const nx = snapAxis(box.x, box.w, linesOf(others, 'x'));
  const ny = snapAxis(box.y, box.h, linesOf(others, 'y'));
  return { x: nx === null ? box.x : nx, y: ny === null ? box.y : ny };
}

B.layout = { SNAP, LOCK, PAD, LAYER, textSize, estimateSize, centerOf, boxesOf,
  layoutNewCards, sideToward, snapBox };
})(window.Garden);