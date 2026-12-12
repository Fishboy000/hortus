/* 设置 → 桌宠 → 花瓣盘（主控）：拖拽换瓣
   花盘按**实际瓣数**均分一圈 —— 与真实花盘的 `--n` 口径同源（pet-menu.css）：
     3 片固定瓣 + 已绑定的自定义瓣，n 瓣就是 360°/n，插一瓣整圈重排、拔一瓣也重排。
   所以这里没有「空槽」：没绑的可选动作全在下方花瓣堆里，拖上来才成为一瓣。
   能做的四件事（与 `重构demo/petal-menu-demo.html` 完全一致）：
     · 堆 → 花瓣：替换（replace 模式）或插到末尾（insert 模式，上限 6 瓣）
     · 堆 → 花心：同「花瓣」，花心只是最容易命中的落点
     · 两片自定义瓣互拖：换位（位置换了，形状跟着走）
     · 自定义瓣 → 花瓣堆的某张卡：与那张卡互换（它上盘、你回堆）
     · 自定义瓣 → 花瓣堆空白：换下（动作回到堆里）
   数据只走 G.pet.prefs.set({ petals })，本地先改、动画先播，落库失败由 prefs toast。
   分工：本文件持状态与指针；落点在 settings-petal-drop.js，动画在 settings-petal-flight.js。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const Geom = G.settingsPetalGeom;
const Drag = G.settingsPetalDrag;
const { el, clear } = G.ui;

const SLOT_N = Geom.SLOT_N;
const MAX_TOTAL = Geom.FIXED_N + SLOT_N;

const st = {
  root: null, ring: null, pile: null, bud: null,
  hint: null, status: null, cnt: null, poolCnt: null,
  custom: [], pool: [], mode: 'replace', angles: {}, drag: null,
};

/* ---------------- 数据 ---------------- */

function flowerIds() { return G.pet.petals.FIXED.concat(st.custom); }

function shapeOf(id) { return id ? G.pet.petals.shape(id) : null; }

/* 堆 = 注册表里「不在花盘上」的可绑定动作。绑定后卡片从堆里消失、解绑后回来，
   这是 demo 的口径，也让「堆里有几张」= 还能再加几瓣。 */
function refreshPool() {
  const fixed = G.pet.petals.FIXED;
  st.pool = G.pet.petals.list()
    .filter((d) => fixed.indexOf(d.id) < 0 && st.custom.indexOf(d.id) < 0);
}

/* 从库里读绑定：空串跳过；固定三瓣不许出现在自定义位；没有形状的 id
   （扩展被摘掉、只剩脏数据）不上盘，但也不主动清库 —— 用户没动它就不替他改数据。 */
function readCustom() {
  const raw = (G.pet.prefs.get().petals || []).slice(0, SLOT_N);
  const out = [];
  for (const id of raw) {
    if (typeof id !== 'string' || !id) continue;
    if (G.pet.petals.FIXED.indexOf(id) >= 0) continue;
    if (!shapeOf(id) || out.indexOf(id) >= 0) continue;
    out.push(id);
  }
  st.custom = out.slice(0, SLOT_N);
}

/* 落库仍是「三个槽位」的形状（后端与 pet-prefs 的 clamp 都按这个口径校验），
   空位补空串；盘上是几瓣由数组里非空项决定，不由槽位数决定。 */
function padSlots() {
  const out = st.custom.slice(0, SLOT_N);
  while (out.length < SLOT_N) out.push('');
  return out;
}

function colors() {
  const cs = st.root ? getComputedStyle(st.root) : null;
  return {
    a: (cs && cs.getPropertyValue('--pb-a').trim()) || '#eda8c8',
    b: (cs && cs.getPropertyValue('--pb-b').trim()) || '#c9649e',
  };
}

/* ---------------- 渲染 ---------------- */

function faceOf(shape) { return Drag.faceHtml(shape || { d: '', label: '' }); }

function renderFlower() {
  clear(st.ring);
  st.angles = {};
  const ids = flowerIds();
  const n = ids.length;
  ids.forEach(function (id, i) {
    const slot = el('div', 'petal-slot');
    slot.style.setProperty('--a', Geom.deg(i, n) + 'deg');
    const node = el('button', 'petal-node');
    node.type = 'button';
    node.dataset.slot = String(i);
    node.dataset.id = id;
    const shape = shapeOf(id);
    node.innerHTML = faceOf(shape);
    if (i < Geom.FIXED_N) {
      node.classList.add('is-fixed');
      node.title = (shape ? shape.label : id) + '（固定花瓣，不可调整）';
    } else {
      node.classList.add('is-custom');
      node.title = (shape ? shape.label : id) + '（拖到别处换位，拖回花瓣堆换下）';
      node.addEventListener('pointerdown', onDown);
    }
    slot.appendChild(node);
    st.ring.appendChild(slot);
    st.angles[id] = Geom.deg(i, n);
  });
  renderMeta();
}

function renderPile() {
  refreshPool();
  clear(st.pile);
  if (!st.pool.length) {
    st.pile.appendChild(el('div', 'petal-empty', '花瓣堆空了，把花盘上的自定义花瓣拖下来'));
    renderMeta();
    return;
  }
  const m = st.pool.length, center = (m - 1) / 2;
  /* 等距排布 + 各自绕底边旋转：一张卡转 45° 后外接宽约 100，拿它做左右边界 */
  const avail = Math.max(240, (st.pile.clientWidth || 460) - 12);
  const gap = m > 1 ? Math.min(56, (avail - 100) / (m - 1)) : 0;
  const step = m > 1 ? Math.min(9.5, 26 / ((m - 1) / 2)) : 0;
  st.pool.forEach(function (d, i) {
    const off = i - center;
    const slot = el('div', 'petal-pslot');
    slot.dataset.id = d.id;
    slot.style.left = 'calc(50% + ' + (off * gap) + 'px)';
    slot.style.setProperty('--r', (off * step) + 'deg');
    slot.style.zIndex = String(60 - Math.round(Math.abs(off) * 10));
    const card = el('button', 'petal-card');
    card.type = 'button';
    card.dataset.id = d.id;
    card.innerHTML = faceOf(d);
    card.title = d.label + '：拖到花盘成为一瓣';
    card.addEventListener('pointerdown', onDown);
    slot.appendChild(card);
    st.pile.appendChild(slot);
  });
  renderMeta();
}

function renderMeta() {
  if (st.cnt) st.cnt.textContent = flowerIds().length + ' 瓣';
  if (st.poolCnt) st.poolCnt.textContent = st.pool.length + ' 张';
}

function log(html) {
  if (!st.status) return;
  st.status.innerHTML = html;
  st.status.animate([{ opacity: .2 }, { opacity: 1 }], { duration: 260, easing: 'ease-out' });
}

function defaultHint() {
  return st.mode === 'insert'
    ? '拖候选到花盘插入一瓣（最多 ' + MAX_TOTAL + ' 瓣）；花盘上的自定义瓣拖回堆里即换下。'
    : '拖候选到某片花瓣上替换它；两片自定义瓣互拖即换位，拖回堆里即换下。';
}

function setHint(text) { if (st.hint) st.hint.textContent = text; }

function setMode(next) {
  st.mode = next;
  if (!st.root) return;
  for (const b of st.root.querySelectorAll('[data-mode]')) b.classList.toggle('on', b.dataset.mode === st.mode);
  setHint(defaultHint());
}

/* ---------------- 指针流程 ---------------- */

function pileRotOf(card) {
  const p = card.parentElement;
  return p ? (parseFloat(p.style.getPropertyValue('--r')) || 0) : 0;
}

function onDown(e) {
  if (e.button !== 0) return;
  const handle = e.currentTarget;
  const fromPile = handle.classList.contains('petal-card');
  const id = handle.dataset.id;
  const index = fromPile ? -1 : st.custom.indexOf(id);
  if (!fromPile && index < 0) return;
  e.preventDefault();
  const rect = handle.getBoundingClientRect();
  const home = 45 + (fromPile ? pileRotOf(handle) : (st.angles[id] || 0));
  st.drag = {
    id: id, from: fromPile ? 'pile' : 'flower', index: index, el: handle, rect: rect,
    x0: e.clientX, y0: e.clientY, x: e.clientX, y: e.clientY,
    size: Drag.sizeOf(handle), rot: home, rotHome: home, rotTarget: home,
    grab: { x: e.clientX - (rect.left + rect.width / 2), y: e.clientY - (rect.top + rect.height / 2) },
    active: false, ghost: null, target: null,
  };
  document.addEventListener('pointermove', onMove);
  document.addEventListener('pointerup', onUp);
  document.addEventListener('pointercancel', onCancel);
  window.addEventListener('blur', onCancel);
}

function stopListeners() {
  document.removeEventListener('pointermove', onMove);
  document.removeEventListener('pointerup', onUp);
  document.removeEventListener('pointercancel', onCancel);
  window.removeEventListener('blur', onCancel);
}

/* ghost 朝向用阻尼追 rotTarget：指针停住时也能继续转到位 */
let ticker = 0;
function tick() {
  ticker = 0;
  const d = st.drag;
  if (!d || !d.ghost) return;
  const diff = Geom.norm(d.rotTarget - d.rot);
  if (Math.abs(diff) > 0.12) {
    d.rot += diff * 0.3;
    Drag.placeGhost(d.ghost, d.x, d.y, d.size, d.grab, d.rot);
  }
  ticker = requestAnimationFrame(tick);
}

function stopTicker() {
  if (ticker) cancelAnimationFrame(ticker);
  ticker = 0;
}

function onMove(e) {
  const d = st.drag;
  if (!d) return;
  d.x = e.clientX;
  d.y = e.clientY;
  if (!d.active) {
    if (Math.hypot(e.clientX - d.x0, e.clientY - d.y0) < 6) return;
    d.active = true;
    d.ghost = Drag.makeGhost(shapeOf(d.id), d.size.w, d.size.h, d.rot, colors());
    document.body.appendChild(d.ghost);
    d.el.classList.add('is-dragging');
    if (!ticker) ticker = requestAnimationFrame(tick);
  }
  Drag.placeGhost(d.ghost, e.clientX, e.clientY, d.size, d.grab, d.rot);
  G.settingsPetalDrop.updateTarget(e.clientX, e.clientY);
}

function onCancel() {
  const d = st.drag;
  if (!d) return;
  stopListeners();
  stopTicker();
  if (d.ghost) d.ghost.remove();
  if (d.el) d.el.classList.remove('is-dragging');
  G.settingsPetalDrop.clearTargets();
  setHint(defaultHint());
  st.drag = null;
}

/* ---------------- 提交 ---------------- */

function save() {
  G.pet.prefs.set({ petals: padSlots() })
    .catch(function () { /* toast 由 prefs 统一弹 */ });
}

function commit(opt) {
  const o = opt || {};
  const F = G.settingsPetalFlight;
  renderFlower();
  renderPile();
  /* ★ 落点必须在创建任何动画之前量好：动画一建，rect 就停在过渡帧上 */
  const list = o.flights || [];
  const flying = {};
  for (const f of list) {
    const m = F.measureTo(f.to);
    if (!m) continue;
    f.toRect = m.rect;
    f.toRot = m.rot;
    flying[f.id] = 1;
  }
  F.flipSlots(o.prevAngles, flying);
  F.flipPile(o.prevPileRects, o.prevPileRots);
  for (const f of list) F.startFlight(f);
  save();
}

function onUp(e) {
  const d = st.drag;
  if (!d) return;
  stopListeners();
  stopTicker();
  if (!d.active) {
    G.settingsPetalDrop.clearTargets();
    setHint(defaultHint());
    st.drag = null;
    return;
  }
  /* ★ 用松手坐标重算一次落点：快速甩过去时最后一次 pointermove 可能还在判定区外 */
  if (e && typeof e.clientX === 'number' && (e.clientX || e.clientY)) {
    d.x = e.clientX;
    d.y = e.clientY;
    G.settingsPetalDrop.updateTarget(e.clientX, e.clientY);
  }
  G.settingsPetalDrop.clearTargets();
  const ghostRect = {
    left: d.x - d.grab.x - d.size.w / 2,
    top: d.y - d.grab.y - d.size.h / 2,
    width: d.size.w, height: d.size.h,
  };
  const snap = G.settingsPetalFlight.snapshot();
  const target = d.target;
  st.drag = null;
  const res = G.settingsPetalDrop.applyDrop(d, target, ghostRect);
  setHint(defaultHint());
  if (!res) {
    /* 没落到有效位置：替身飞回原处，落定后再恢复原节点可见 */
    if (d.ghost) {
      Drag.flyBack(d.ghost, d.rect, d.size, function () {
        if (d.el) d.el.classList.remove('is-dragging');
      });
    } else if (d.el) d.el.classList.remove('is-dragging');
    return;
  }
  if (d.ghost) d.ghost.remove();
  if (d.el) d.el.classList.remove('is-dragging');
  commit({ prevAngles: snap.prevAngles, prevPileRects: snap.prevPileRects,
    prevPileRots: snap.prevPileRots, flights: res.flights });
}

/* ---------------- 装配 ---------------- */

const BUD_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="2.6"/>'
  + '<path d="M12 9c-1.2-3.2-3.6-4.4-6-4 0 3.2 1.8 5.2 5.4 5.6M12 15c1.2 3.2 3.6 4.4 6 4 0-3.2-1.8-5.2-5.4-5.6"/></svg>';

function skeleton() {
  return '<div class="petal-top">'
    + '<div class="petal-stage"><span class="petal-stage-tag">花盘</span>'
    + '<div class="petal-flower"><div class="petal-orbit"></div><div class="petal-ring"></div>'
    + '<button type="button" class="petal-bud" title="拖到这里插入一瓣">' + BUD_SVG + '</button>'
    + '</div></div>'
    + '<div class="petal-side">'
    + '<div class="petal-side-h"><b>花盘</b>固定三瓣 + 自定义瓣<span class="cnt"></span></div>'
    + '<div class="petal-mode"><div class="seg">'
    + '<button type="button" data-mode="replace" class="on">替换</button>'
    + '<button type="button" data-mode="insert">插入</button>'
    + '</div></div>'
    + '<p class="petal-hint"></p><div class="petal-status"></div>'
    + '</div></div>'
    + '<div class="petal-pilewrap"><div class="petal-side-h"><b>花瓣堆 · 待选</b>'
    + '悬停弹出 · 拖到花盘<span class="cnt"></span></div><div class="petal-pile"></div></div>'
    + '<div class="petal-foot"><button type="button" class="btn btn-mini" data-act="reset">花瓣恢复默认</button></div>';
}

function mount(host) {
  if (st.root) return st.root;
  st.root = el('div', 'petal-board');
  st.root.innerHTML = skeleton();
  st.ring = st.root.querySelector('.petal-ring');
  st.pile = st.root.querySelector('.petal-pile');
  st.bud = st.root.querySelector('.petal-bud');
  st.hint = st.root.querySelector('.petal-hint');
  st.status = st.root.querySelector('.petal-status');
  st.cnt = st.root.querySelector('.petal-top .cnt');
  st.poolCnt = st.root.querySelector('.petal-pilewrap .cnt');
  host.appendChild(st.root);
  st.root.addEventListener('click', onBoardClick);
  readCustom();
  renderFlower();
  renderPile();
  setMode('replace');
  log('拖一瓣试试：悬停到花盘上会先对齐朝向');
  return st.root;
}

function onBoardClick(e) {
  const modeBtn = e.target.closest && e.target.closest('[data-mode]');
  if (modeBtn) { setMode(modeBtn.dataset.mode); return; }
  const act = e.target.closest && e.target.closest('[data-act]');
  if (act && act.dataset.act === 'reset') {
    const def = (G.pet.prefs.DEFAULTS.petals || []).slice(0, SLOT_N);
    G.pet.prefs.set({ petals: def });
    readCustom();
    commit({ prevAngles: Object.assign({}, st.angles) });
    log('花瓣已恢复默认');
  }
}

/* 外部改动（库里的值晚到 / 别处改了 petals）时对齐，不重建正在拖的 DOM */
function sync() {
  if (!st.root || st.drag) return;
  const before = st.custom.join('|');
  readCustom();
  if (before === st.custom.join('|')) { renderMeta(); return; }
  renderFlower();
  renderPile();
}

window.addEventListener('resize', function () {
  if (!st.root || st.drag) return;
  renderPile();
});

G.settingsPetalCtx = { st: st, ids: flowerIds, shapeOf: shapeOf, colors: colors,
  log: log, setHint: setHint, defaultHint: defaultHint };

G.settingsPetal = { mount: mount, sync: sync };
})(window.Garden);
