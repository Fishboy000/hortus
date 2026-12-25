/* 白板连线自动回避节点：默认仍是原来的自然贝塞尔；当默认曲线穿过卡片框时，
   用带安全边距的正交网格找一条绕行折线，再对拐角做圆角平滑（保持纯几何、无 DOM）。
   端点先沿所在边法线伸出一小段 stub，绕行只在 stub 之间进行，保证箭头/标签仍贴合锚点。 */
window.Garden = window.Garden || {};
(function (G) {
'use strict';

const B = G.whiteboard = G.whiteboard || {};
const PAD = 28;            // 绕行时距卡片框的安全距离（大圆角也留得开）
const STUB = 40;           // 端点沿法线伸出的直线段
const COLLIDE_PAD = 4;     // 判定默认曲线是否撞到其它卡片时的缓冲
const CORNER = 64;         // 绕行折线拐角大圆弧半径上限
const ROUTE_MARGIN = 180;  // 只把端点包围盒外扩这么多范围内的卡片纳入绕行网格
const EPS = 0.5;
const SAMPLES = 36;
const DIRS = [[1, 0], [-1, 0], [0, 1], [0, -1]];

function rectOf(n, pad) {
  return { x: n.x - pad, y: n.y - pad, w: n.w + pad * 2, h: n.h + pad * 2 };
}

function inside(pt, r) {
  return pt.x > r.x + EPS && pt.x < r.x + r.w - EPS
    && pt.y > r.y + EPS && pt.y < r.y + r.h - EPS;
}

function segHitsRect(a, b, r) {
  const loX = r.x + EPS, hiX = r.x + r.w - EPS;
  const loY = r.y + EPS, hiY = r.y + r.h - EPS;
  if (loX >= hiX || loY >= hiY) return false;
  let t0 = 0, t1 = 1;
  const dx = b.x - a.x, dy = b.y - a.y;
  for (const [p, d, lo, hi] of [[a.x, dx, loX, hiX], [a.y, dy, loY, hiY]]) {
    if (Math.abs(d) < 1e-9) {
      if (p <= lo || p >= hi) return false;
      continue;
    }
    let u0 = (lo - p) / d, u1 = (hi - p) / d;
    if (u0 > u1) { const tmp = u0; u0 = u1; u1 = tmp; }
    t0 = Math.max(t0, u0); t1 = Math.min(t1, u1);
    if (t0 >= t1) return false;
  }
  return Math.min(t1, 1) - Math.max(t0, 0) > 1e-6;
}

function clearSeg(a, b, rects) {
  for (const r of rects) if (segHitsRect(a, b, r)) return false;
  return true;
}

function cubicHits(c, rects) {
  for (let i = 0; i <= SAMPLES; i++) {
    const t = i / SAMPLES, u = 1 - t;
    const pt = {
      x: u * u * u * c.p.x + 3 * u * u * t * c.c1.x + 3 * u * t * t * c.c2.x + t * t * t * c.q.x,
      y: u * u * u * c.p.y + 3 * u * u * t * c.c1.y + 3 * u * t * t * c.c2.y + t * t * t * c.q.y,
    };
    for (const r of rects) if (inside(pt, r)) return true;
  }
  return false;
}

function uniqSorted(nums) {
  const sorted = nums.slice().sort((a, b) => a - b);
  const out = [];
  for (const v of sorted) {
    if (!out.length || Math.abs(v - out[out.length - 1]) > 1e-6) out.push(v);
  }
  return out;
}

function nearestIdx(arr, v) {
  let best = 0, dist = Infinity;
  for (let i = 0; i < arr.length; i++) {
    const d = Math.abs(arr[i] - v);
    if (d < dist) { dist = d; best = i; }
  }
  return best;
}

function stepId(xs, ys, rects, cx, cy, dxy) {
  const nx = xs.length, ny = ys.length;
  const ix = cx + dxy[0], iy = cy + dxy[1];
  if (ix < 0 || ix >= nx || iy < 0 || iy >= ny) return -1;
  const p = { x: xs[ix], y: ys[iy] };
  if (rects.some((r) => inside(p, r))) return -1;
  const mid = { x: (xs[cx] + xs[ix]) / 2, y: (ys[cy] + ys[iy]) / 2 };
  if (rects.some((r) => inside(mid, r))) return -1;
  return iy * nx + ix;
}

function tracePath(prev, goal, start, nx, xs, ys) {
  const out = [];
  let id = goal;
  while (id !== -1) {
    const x = id % nx, y = (id - x) / nx;
    out.push({ x: xs[x], y: ys[y] });
    if (id === start) break;
    id = prev[id];
  }
  out.reverse();
  return out;
}

function gridRoute(start, goal, rects) {
  const near = rects.filter((r) => {
    const minX = Math.min(start.x, goal.x) - ROUTE_MARGIN;
    const maxX = Math.max(start.x, goal.x) + ROUTE_MARGIN;
    const minY = Math.min(start.y, goal.y) - ROUTE_MARGIN;
    const maxY = Math.max(start.y, goal.y) + ROUTE_MARGIN;
    return r.x < maxX && r.x + r.w > minX && r.y < maxY && r.y + r.h > minY;
  });
  const xs = uniqSorted([start.x, goal.x, ...near.flatMap((r) => [r.x, r.x + r.w])]);
  const ys = uniqSorted([start.y, goal.y, ...near.flatMap((r) => [r.y, r.y + r.h])]);
  if (xs.length * ys.length > 30000) return null;
  const sx = nearestIdx(xs, start.x), sy = nearestIdx(ys, start.y);
  const gx = nearestIdx(xs, goal.x), gy = nearestIdx(ys, goal.y);
  const nx = xs.length, total = nx * ys.length;
  const startId = sy * nx + sx, goalId = gy * nx + gx;
  if (rects.some((r) => inside({ x: xs[sx], y: ys[sy] }, r)
    || inside({ x: xs[gx], y: ys[gy] }, r))) return null;
  if (startId === goalId) return [start, goal];
  const prev = new Int32Array(total).fill(-1);
  const seen = new Uint8Array(total);
  const queue = [startId];
  seen[startId] = 1;
  for (let head = 0; head < queue.length; head++) {
    const cur = queue[head];
    if (cur === goalId) break;
    const cx = cur % nx, cy = (cur - cx) / nx;
    for (const d of DIRS) {
      const id = stepId(xs, ys, rects, cx, cy, d);
      if (id < 0 || seen[id]) continue;
      seen[id] = 1;
      prev[id] = cur;
      queue.push(id);
    }
  }
  if (!seen[goalId]) return null;
  return tracePath(prev, goalId, startId, nx, xs, ys);
}

function simplify(pts) {
  const out = [];
  for (const p of pts) {
    const last = out[out.length - 1];
    if (last && Math.hypot(p.x - last.x, p.y - last.y) < 0.01) continue;
    while (out.length >= 2) {
      const a = out[out.length - 2], b = out[out.length - 1];
      const cross = (b.x - a.x) * (p.y - b.y) - (b.y - a.y) * (p.x - b.x);
      const dot = (b.x - a.x) * (p.x - b.x) + (b.y - a.y) * (p.y - b.y);
      if (Math.abs(cross) < 0.01 && dot >= 0) out.pop();
      else break;
    }
    out.push(p);
  }
  return out;
}

function shortcut(pts, rects) {
  if (pts.length <= 2) return pts.slice();
  const out = [pts[0]];
  let i = 0;
  while (i < pts.length - 1) {
    let j = pts.length - 1;
    for (; j > i + 1; j--) if (clearSeg(pts[i], pts[j], rects)) break;
    out.push(pts[j]);
    i = j;
  }
  return out;
}

function f(v) { return Math.round(v * 100) / 100; }

function roundedPath(pts) {
  let d = 'M' + f(pts[0].x) + ',' + f(pts[0].y);
  for (let i = 1; i < pts.length - 1; i++) {
    const prev = pts[i - 1], cur = pts[i], next = pts[i + 1];
    const v1x = prev.x - cur.x, v1y = prev.y - cur.y;
    const v2x = next.x - cur.x, v2y = next.y - cur.y;
    const l1 = Math.hypot(v1x, v1y), l2 = Math.hypot(v2x, v2y);
    const r = Math.min(CORNER, l1 * 0.45, l2 * 0.45);
    if (r < 1) { d += ' L' + f(cur.x) + ',' + f(cur.y); continue; }
    const ax = cur.x + v1x / l1 * r, ay = cur.y + v1y / l1 * r;
    const bx = cur.x + v2x / l2 * r, by = cur.y + v2y / l2 * r;
    d += ' L' + f(ax) + ',' + f(ay) + ' Q' + f(cur.x) + ',' + f(cur.y) + ' ' + f(bx) + ',' + f(by);
  }
  const last = pts[pts.length - 1];
  return d + ' L' + f(last.x) + ',' + f(last.y);
}

function polyMid(pts) {
  let total = 0;
  for (let i = 1; i < pts.length; i++) total += Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
  let remain = total / 2;
  for (let i = 1; i < pts.length; i++) {
    const seg = Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
    if (remain <= seg || i === pts.length - 1) {
      const t = seg > 0 ? Math.max(0, Math.min(1, remain / seg)) : 0;
      return { x: pts[i - 1].x + (pts[i].x - pts[i - 1].x) * t,
        y: pts[i - 1].y + (pts[i].y - pts[i - 1].y) * t };
    }
    remain -= seg;
  }
  return { x: pts[0].x, y: pts[0].y };
}

function rectsOf(nodes, a, b, pad, ownPad) {
  const out = [];
  for (const n of nodes || []) {
    if (!n || n.type === 'group') continue;
    const own = (a && n.id === a.id) || (b && n.id === b.id);
    out.push(rectOf(n, own ? (ownPad == null ? pad : ownPad) : pad));
  }
  return out;
}

function curve(a, sa, b, sb, nodes) {
  if (!a || !b) return B.geo.bezier(a, sa, b, sb);
  const def = B.geo.bezier(a, sa, b, sb);
  if (a.id === b.id) return def;
  const list = (nodes || []).filter((n) => n && n.type !== 'group');
  if (!list.length) return def;
  if (!cubicHits(def, rectsOf(list, a, b, COLLIDE_PAD, 0))) return def;
  const rects = rectsOf(list, a, b, PAD);
  const p1 = B.geo.outward(def.p, sa, STUB);
  const q1 = B.geo.outward(def.q, sb, STUB);
  if (rects.some((r) => inside(p1, r) || inside(q1, r))) return def;
  const route = gridRoute(p1, q1, rects);
  if (!route) return def;
  const midPts = simplify(shortcut(simplify(route), rects));
  const pts = simplify([def.p, ...midPts, def.q]);
  return { p: def.p, q: def.q, c1: p1, c2: q1, mid: polyMid(pts), d: roundedPath(pts) };
}

/* 自由光标（还没吸附到卡片）用的自然弯曲预览：把光标当零尺寸虚拟目标，
   目标侧按光标相对卡片中心的方向选朝向卡片的一侧，保证两端切线都自然。 */
function curveToPoint(a, sa, pt, nodes) {
  if (!a) return null;
  const dx = pt.x - (a.x + a.w / 2), dy = pt.y - (a.y + a.h / 2);
  const sb = Math.abs(dx) >= Math.abs(dy)
    ? (dx >= 0 ? 'left' : 'right') : (dy >= 0 ? 'top' : 'bottom');
  const virtual = { id: '__route_pt__', x: pt.x, y: pt.y, w: 0, h: 0, type: 'text' };
  return curve(a, sa, virtual, sb, nodes);
}

B.route = { curve, curveToPoint };
})(window.Garden);