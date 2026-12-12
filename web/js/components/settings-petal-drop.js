/* 设置 → 桌宠 → 花瓣盘 · 落点层
   回答两个问题：指针底下是什么、松手之后花盘变成什么样。
   这里会改 st.custom（唯一改数据的地方除 reset 外），但不碰 DOM 与动画：
   改完只返回 flights 描述，渲染和飞行交给 settings-petal-flight.js。

   命中优先用 elementFromPoint，而不是算距离 —— 花瓣是旋转 45° 的方块，
   圆心距会把「明明在花瓣上」判到隔壁；算距离只用在花盘空白处兜底。

   ★ 花盘瓣数不固定（3~6），所以「第几片」一律按当前渲染顺序算，
   不要拿固定槽位号去比：插一瓣之后所有人的序号都会变。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const Geom = G.settingsPetalGeom;
const MAX_TOTAL = Geom.FIXED_N + Geom.SLOT_N;
const PS = Geom.PS;

function st() { return G.settingsPetalCtx.st; }
function ids() { return G.settingsPetalCtx.ids(); }
function shapeOf(id) { return G.settingsPetalCtx.shapeOf(id); }
function nameOf(id) { const s = shapeOf(id); return s ? s.label : id; }

function budCenter() {
  const r = st().bud.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
}

function hitAt(x, y) {
  const node = document.elementFromPoint(x, y);
  if (!node || !node.closest) return { kind: 'none' };
  const p = node.closest('.petal-node');
  if (p) {
    const custom = p.classList.contains('is-custom');
    return { kind: custom ? 'petal' : 'fixed', id: p.dataset.id, el: p };
  }
  if (node.closest('.petal-bud')) return { kind: 'bud' };
  const c = node.closest('.petal-card');
  if (c) return { kind: 'card', id: c.dataset.id, el: c };
  if (node.closest('.petal-pilewrap')) return { kind: 'pile' };
  if (node.closest('.petal-stage')) return { kind: 'stage' };
  return { kind: 'none' };
}

/* 指针落在花盘的哪一片上：压到自定义瓣就是它本人；压到固定瓣 / 花心 / 瓣缝里
   就退到最近的那片自定义瓣（固定瓣不能替换，但用户看到的「花」是一整朵）。 */
function customIndexAt(hit, x, y) {
  if (hit.kind === 'petal') {
    const i = st().custom.indexOf(hit.id);
    if (i >= 0) return i;
  }
  if (hit.kind === 'stage' && !Geom.inFlower(budCenter(), x, y)) return -1;
  return Geom.nearestSlot(budCenter(), x, y, ids().length);
}

function resolve(x, y) {
  const d = st().drag;
  if (!d) return null;
  const hit = hitAt(x, y);
  if (d.from === 'pile') {
    const onFlower = hit.kind === 'petal' || hit.kind === 'fixed' || hit.kind === 'bud'
      || (hit.kind === 'stage' && Geom.inFlower(budCenter(), x, y));
    if (!onFlower) return null;
    const full = ids().length >= MAX_TOTAL;
    if (st().mode === 'insert') return full ? { type: 'full' } : { type: 'insert' };
    const i = customIndexAt(hit, x, y);
    /* 盘上一片自定义瓣都没有时「替换」无对象可换：直接当插入，否则用户拖上去毫无反应 */
    if (i < 0) return full ? { type: 'full' } : { type: 'insert' };
    return { type: 'replace', index: i };
  }
  if (hit.kind === 'card') return { type: 'swapIn', card: hit.id, el: hit.el };
  if (hit.kind === 'petal' && hit.id !== d.id) return { type: 'swapSelf', other: hit.id, el: hit.el };
  if (hit.kind === 'pile' || hit.kind === 'card') return { type: 'remove' };
  return null;
}

function clearTargets() {
  const root = st().root;
  if (!root) return;
  for (const n of root.querySelectorAll('.is-target')) n.classList.remove('is-target');
}

/* 悬停即对齐：拖到哪一瓣上方，替身先转到那一瓣的朝向，松手只剩几像素吸附 */
function alignRot(r) {
  const s = st();
  if (!s.drag) return 45;
  if (!r || r.type === 'full' || r.type === 'remove' || r.type === 'swapIn') return s.drag.rotHome;
  if (r.type === 'insert') {
    const n = ids().length + 1;
    return 45 + Geom.deg(n - 1, n);
  }
  if (r.type === 'replace') return 45 + Geom.deg(Geom.FIXED_N + r.index, ids().length);
  if (r.type === 'swapSelf') return 45 + (s.angles[r.other] || 0);
  return s.drag.rotHome;
}

function hintFor(r) {
  const d = st().drag;
  const me = nameOf(d.id);
  if (r.type === 'full') return '花盘已满（最多 ' + MAX_TOTAL + ' 瓣），切到「替换」或先把花瓣拖回花瓣堆。';
  if (r.type === 'insert') return '松开：插入「' + me + '」，花盘按 ' + (ids().length + 1) + ' 瓣重排。';
  if (r.type === 'replace') return '松开：用「' + me + '」替换「' + nameOf(st().custom[r.index]) + '」。';
  if (r.type === 'swapSelf') return '松开：「' + me + '」与「' + nameOf(r.other) + '」交换位置。';
  if (r.type === 'swapIn') {
    const card = st().pool.filter((x) => x.id === r.card)[0];
    return '松开：「' + me + '」与花瓣堆的「' + (card ? card.label : r.card) + '」互换。';
  }
  return '松开：把「' + me + '」放回花瓣堆。';
}

function paint(r) {
  const s = st();
  if (!s.drag) return;
  if (!r) return;
  if (r.type === 'insert') { s.bud.classList.add('is-target'); return; }
  if (r.type === 'replace') {
    const el = s.root.querySelector('.petal-node.is-custom[data-id="' + s.custom[r.index] + '"]');
    if (el) el.classList.add('is-target');
    return;
  }
  if (r.type === 'swapSelf' || r.type === 'swapIn') { r.el.classList.add('is-target'); return; }
  if (r.type === 'remove') s.root.querySelector('.petal-pilewrap').classList.add('is-target');
}

function updateTarget(x, y) {
  const s = st();
  if (!s.drag) return;
  const r = resolve(x, y);
  clearTargets();
  s.drag.target = r && r.type !== 'full' ? r : null;
  s.drag.rotTarget = alignRot(r);
  paint(r);
  G.settingsPetalCtx.setHint(r ? hintFor(r) : G.settingsPetalCtx.defaultHint());
}

/* ---------------- 数据变更 ---------------- */

function nodeOf(id) { return st().root.querySelector('.petal-node.is-custom[data-id="' + id + '"]'); }

function rectOf(id) {
  const n = nodeOf(id);
  return n ? n.getBoundingClientRect() : null;
}

function slotFlight(id, from, rot) {
  return { id: id, shape: shapeOf(id), from: from, size: { w: PS, h: PS }, rot: rot, to: { kind: 'slot', id: id } };
}

function pileFlight(id, from, rot) {
  return { id: id, shape: shapeOf(id), from: from, size: { w: PS, h: PS }, rot: rot, to: { kind: 'pile', id: id } };
}

/* 两瓣互换序号：形状跟着走，位置也换 */
function swapFlights(a, b, ghostRect, aRot) {
  const s = st();
  const bRect = rectOf(b), bRot = 45 + (s.angles[b] || 0);
  const ia = s.custom.indexOf(a), ib = s.custom.indexOf(b);
  if (ia < 0 || ib < 0) return null;
  s.custom[ia] = b;
  s.custom[ib] = a;
  G.settingsPetalCtx.log('换位：<b>' + nameOf(a) + '</b> ↔ ' + nameOf(b));
  return [slotFlight(a, ghostRect, aRot), slotFlight(b, bRect, bRot)];
}

function applyDrop(d, r, ghostRect) {
  const s = st();
  if (!r) return null;
  if (r.type === 'insert') {
    if (s.custom.length >= Geom.SLOT_N) return null;
    s.custom.push(d.id);
    G.settingsPetalCtx.log('插入：<b>' + nameOf(d.id) + '</b>，花盘重排为 ' + ids().length + ' 瓣');
    return { flights: [slotFlight(d.id, ghostRect, d.rot)] };
  }
  if (r.type === 'replace') {
    const old = s.custom[r.index];
    const oldRect = rectOf(old);
    const oldRot = 45 + (s.angles[old] || 0);
    s.custom[r.index] = d.id;
    G.settingsPetalCtx.log('替换：<b>' + nameOf(d.id) + '</b> → ' + nameOf(old) + '（' + nameOf(old) + '回到花瓣堆）');
    return { flights: [slotFlight(d.id, ghostRect, d.rot), pileFlight(old, oldRect, oldRot)] };
  }
  if (r.type === 'swapSelf') {
    const flights = swapFlights(d.id, r.other, ghostRect, d.rot);
    return flights ? { flights: flights } : null;
  }
  if (r.type === 'swapIn') {
    const ci = s.custom.indexOf(d.id);
    if (ci < 0) return null;
    s.custom[ci] = r.card;
    G.settingsPetalCtx.log('互换：<b>' + nameOf(d.id) + '</b> ↔ ' + nameOf(r.card) + '（' + nameOf(r.card) + '进花盘）');
    return { flights: [slotFlight(r.card, r.el.getBoundingClientRect(), 45 + pileRot(r.el)),
      pileFlight(d.id, d.rect, d.rot)] };
  }
  if (r.type === 'remove') {
    const at = s.custom.indexOf(d.id);
    if (at < 0) return null;
    s.custom.splice(at, 1);
    G.settingsPetalCtx.log('移出：<b>' + nameOf(d.id) + '</b> 回到花瓣堆');
    return { flights: [pileFlight(d.id, d.rect, d.rot)] };
  }
  return null;
}

function pileRot(el) {
  const p = el.parentElement;
  return p ? (parseFloat(p.style.getPropertyValue('--r')) || 0) : 0;
}

G.settingsPetalDrop = { budCenter, hitAt, resolve, clearTargets, updateTarget, applyDrop };
})(window.Garden);
