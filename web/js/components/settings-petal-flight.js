/* 设置 → 桌宠 → 花瓣盘 · 动画层
   只负责「从哪个矩形飞到哪个矩形」和「其余花瓣怎么补间」：
   花盘靠 FLIP 转角度、花瓣堆靠 FLIP 位移 + 反向补间文字、跨区则播一段飞行。

   ★ 顺序铁律：落点必须在创建任何 FLIP / 飞行动画之前量好。
   动画一建，getBoundingClientRect 读到的是过渡中的那一帧，替身会飞到半路。
   所以 commit 的流程固定为 render → measure → flip → fly，四步不许调换。

   ★ 瓣数会变（3~6），所以「第 i 瓣」必须按**渲染顺序**现算：
   插一瓣之后固定瓣的角度也跟着变（0、360/n、2·360/n），它们也要补间，
   只转自定义瓣会看到三片固定瓣「瞬移」。

   状态不在本文件：绑定列表 / 池子 / 角度表由 settings-petal.js 的 st 持有。
   本文件只读，不写 st（measureTo 也不改 custom）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const Geom = G.settingsPetalGeom;
const Drag = G.settingsPetalDrag;
const PS = Geom.PS;

function st() { return G.settingsPetalCtx.st; }
function ids() { return G.settingsPetalCtx.ids(); }

function budCenter() {
  const r = st().bud.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
}

/* 目标位置：花瓣用几何算（不量 DOM，整圈正在重排时会量到旧角度），花瓣堆用实际卡片 */
function measureTo(spec) {
  const s = st();
  if (spec.kind === 'slot') {
    const list = ids();
    const i = list.indexOf(spec.id);
    if (i < 0) return null;
    const c = Geom.slotCenter(budCenter(), i, list.length);
    return {
      rect: { left: c.x - PS / 2, top: c.y - PS / 2, width: PS, height: PS },
      rot: 45 + Geom.deg(i, list.length),
    };
  }
  const card = s.root.querySelector('.petal-pslot[data-id="' + spec.id + '"] .petal-card');
  if (!card) return null;
  const p = card.parentElement;
  return { rect: card.getBoundingClientRect(), rot: 45 + (parseFloat(p.style.getPropertyValue('--r')) || 0) };
}

function startFlight(f) {
  const s = st();
  const sel = f.to.kind === 'slot'
    ? '.petal-node[data-id="' + f.id + '"]'
    : '.petal-pslot[data-id="' + f.id + '"] .petal-card';
  const target = s.root.querySelector(sel);
  if (target) target.classList.add('is-arriving');
  Drag.flyTo({
    shape: f.shape, from: f.from, size: f.size, rot: f.rot, toRect: f.toRect, toRot: f.toRot,
    colors: G.settingsPetalCtx.colors(),
    onLand: function () {
      if (!target) return;
      target.classList.remove('is-arriving');
      target.animate([{ scale: .86, opacity: .35 }, { scale: 1, opacity: 1 }],
        { duration: 280, easing: 'cubic-bezier(.2,1.5,.4,1)' });
    },
  });
}

/* 盘上其余花瓣：角度变了就补转（含固定三瓣），新出现的那片播入场缩放 */
function flipSlots(prev, flying) {
  const s = st();
  if (!prev) return;
  for (const node of s.root.querySelectorAll('.petal-node')) {
    const id = node.dataset.id;
    if (!id) continue;
    const to = s.angles[id];
    if (to == null) continue;
    if (flying[id]) { node.classList.add('is-arriving'); continue; }
    const from = prev[id];
    if (from == null) {
      node.animate([{ scale: 0, opacity: 0 }, { scale: 1, opacity: 1 }],
        { duration: 420, easing: 'cubic-bezier(.2,1.35,.4,1)' });
      continue;
    }
    const delta = Geom.norm(to - from);
    if (Math.abs(delta) < .01) continue;
    /* 520ms：比飞行早收尾，落地时整圈已经转到位 */
    node.parentElement.animate([{ rotate: (to - delta) + 'deg' }, { rotate: to + 'deg' }],
      { duration: 520, easing: 'cubic-bezier(.22,1,.36,1)' });
  }
}

/* 花瓣堆：位置 / 扇面角度变了才补间，没动的不碰（否则每帧都在闪） */
function flipPile(prevRects, prevRots) {
  const s = st();
  if (!prevRects) return;
  for (const slot of s.root.querySelectorAll('.petal-pslot')) {
    const id = slot.dataset.id;
    const old = prevRects[id];
    const now = slot.getBoundingClientRect();
    const dx = old ? old.left - now.left : 0, dy = old ? old.top - now.top : 0;
    const to = parseFloat(slot.style.getPropertyValue('--r')) || 0;
    const from = prevRots && prevRots[id];
    const rotChanged = from != null && Math.abs(from - to) > .1;
    if (Math.abs(dx) < .5 && Math.abs(dy) < .5 && !rotChanged) continue;
    const kf = [{ translate: dx + 'px ' + dy + 'px' }, { translate: '0 0' }];
    if (rotChanged) { kf[0].rotate = from + 'deg'; kf[1].rotate = to + 'deg'; }
    slot.animate(kf, { duration: 480, easing: 'cubic-bezier(.22,1,.36,1)' });
    if (rotChanged) {
      const face = slot.querySelector('.petal-face');
      if (face) face.animate([{ rotate: (-45 - from) + 'deg' }, { rotate: (-45 - to) + 'deg' }],
        { duration: 480, easing: 'cubic-bezier(.22,1,.36,1)' });
    }
  }
}

/* 拖拽开始前的快照：旧角度 + 花瓣堆旧矩形 / 旧扇角 */
function snapshot() {
  const s = st();
  const rects = {}, rots = {};
  for (const slot of s.root.querySelectorAll('.petal-pslot')) {
    rects[slot.dataset.id] = slot.getBoundingClientRect();
    rots[slot.dataset.id] = parseFloat(slot.style.getPropertyValue('--r')) || 0;
  }
  return { prevAngles: Object.assign({}, s.angles), prevPileRects: rects, prevPileRots: rots };
}

G.settingsPetalFlight = { measureTo, startFlight, flipSlots, flipPile, snapshot };
})(window.Garden);
