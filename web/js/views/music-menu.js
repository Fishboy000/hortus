window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* 音乐卡「播放模式」小方块按钮（12-16 从旧三点面板提出来，放进操作按钮排）：
   顺序 / 随机 / 循环三态统一画成两条箭头；点按切换时对贝塞尔曲线与控制点做 460ms 插值 ——
   顺序（两条平行直箭头）→ 随机（两条箭头交叉弯曲）→ 循环（两条箭头首尾留缝、围成正圆）。
   三态都不高亮，外观与旁边操作按钮同一套（透明底 + 通行 hover）。
   只改 SVG 四个 path 的 d 属性，按钮节点从不重建（按下期间被换掉会丢 click）。
   prefers-reduced-motion 时直接跳变，不做过渡。 */

const P = () => G.musicPlayer;
/* a/b 主干三次贝塞尔 [x0,y0, x1,y1, x2,y2, x3,y3]；ah/bh 箭头翼 [左翼x,y, 尖端x,y, 右翼x,y] */
const SHAPES = {
  order:   { a: [4, 8, 9.3, 8, 14.7, 8, 20, 8],     ah: [17.4, 5.8, 20, 8, 17.4, 10.2],
             b: [4, 16, 9.3, 16, 14.7, 16, 20, 16],  bh: [17.4, 13.8, 20, 16, 17.4, 18.2] },
  shuffle: { a: [4, 7, 10.5, 7, 13.5, 17, 20, 17],  ah: [17.4, 14.8, 20, 17, 17.4, 19.2],
             b: [4, 17, 10.5, 17, 13.5, 7, 20, 7],   bh: [17.4, 4.8, 20, 7, 17.4, 9.2] },
  /* 循环：圆心 (12,12) 半径 7.5 的正圆，两条弧各让出 14°，首尾留 ~3.6 单位缝（不贴合）；
     单段三次贝塞尔手柄 h = 4/3·tan(152°/4)·r ≈ 7.82，控制点沿端点切线取值。 */
  loop:    { a: [4.72, 10.19, 6.62, 2.6, 17.38, 2.6, 19.28, 10.19],  ah: [17.09, 7.43, 19.28, 10.19, 19.91, 6.73],
             b: [19.28, 13.81, 17.38, 21.4, 6.62, 21.4, 4.72, 13.81], bh: [6.9, 16.57, 4.72, 13.81, 4.09, 17.27] }
};
const PARTS = ['a', 'ah', 'b', 'bh'];
const DUR = 460;

let btn = null, unsub = null, shown = null, raf = 0;

function clone(shape) {
  const out = {};
  PARTS.forEach(function (k) { out[k] = shape[k].slice(); });
  return out;
}
function lerp(from, to, k) {
  const out = {};
  PARTS.forEach(function (key) {
    out[key] = from[key].map(function (v, i) { return v + (to[key][i] - v) * k; });
  });
  return out;
}
function num(v) { return Math.round(v * 100) / 100; }
function bodyD(p) {
  return 'M' + num(p[0]) + ' ' + num(p[1]) + 'C' + num(p[2]) + ' ' + num(p[3]) + ' '
    + num(p[4]) + ' ' + num(p[5]) + ' ' + num(p[6]) + ' ' + num(p[7]);
}
function headD(h) {
  return 'M' + num(h[0]) + ' ' + num(h[1]) + 'L' + num(h[2]) + ' ' + num(h[3]) + 'L' + num(h[4]) + ' ' + num(h[5]);
}
function paint(shape) {
  if (!btn) return;
  btn.querySelector('.mo-a').setAttribute('d', bodyD(shape.a));
  btn.querySelector('.mo-ah').setAttribute('d', headD(shape.ah));
  btn.querySelector('.mo-b').setAttribute('d', bodyD(shape.b));
  btn.querySelector('.mo-bh').setAttribute('d', headD(shape.bh));
}
function labelOf(mode) {
  const p = P();
  return (p && p.MODE_LABEL && p.MODE_LABEL[mode]) || '顺序播放';
}

function draw(mode, animate) {
  if (!btn) return;
  const shape = SHAPES[mode] || SHAPES.order;
  btn.title = '播放模式：' + labelOf(mode) + '（点击切换）';
  btn.setAttribute('aria-label', '播放模式：' + labelOf(mode));
  if (raf) { cancelAnimationFrame(raf); raf = 0; }
  const from = clone(shown || shape);
  const same = String(from.a) === String(shape.a) && String(from.b) === String(shape.b);
  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!animate || reduce || same) { paint(shape); shown = clone(shape); return; }
  const t0 = performance.now();
  const step = function (now) {
    const k = Math.min(1, Math.max(0, (now - t0) / DUR));
    const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;   // easeInOutCubic
    shown = lerp(from, shape, e);
    paint(shown);
    if (k < 1) raf = requestAnimationFrame(step);
    else { raf = 0; shown = clone(shape); }
  };
  raf = requestAnimationFrame(step);
}

function onClick() {
  const p = P();
  if (!p) return;
  Promise.resolve(p.cycleMode()).then(function () {
    if (G.ui && G.ui.toast) G.ui.toast('播放模式：' + labelOf(p.mode()));
  }).catch(function () { /* 播放器未响应时保持原样 */ });
}

function build(card) {
  const host = card && card.querySelector('.mcard-transport');
  if (!host) return null;
  const el = document.createElement('button');
  el.type = 'button';
  el.className = 'mcard-iconbtn mcard-modebtn';
  el.setAttribute('aria-label', '播放模式');
  el.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" '
    + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    + '<path class="mo-a"/><path class="mo-ah"/><path class="mo-b"/><path class="mo-bh"/></svg>';
  host.appendChild(el);
  return el;
}

/* 挂进卡片的操作按钮排（紧跟「下一首」）。订阅播放器：模式变了才重画，
   timeupdate 每秒推好几次快照但 mode 不变，直接跳过。 */
function mount(card) {
  unmount();
  btn = card && card.querySelector('.mcard-modebtn');
  if (!btn) btn = build(card);
  if (!btn) return;
  btn.onclick = onClick;
  shown = null;
  const p = P();
  if (!p || !p.subscribe) return;
  unsub = p.subscribe(function (snap) {
    if (!btn) return;
    const mode = (snap && snap.mode) || 'order';
    if (mode === btn.dataset.mode && shown) return;
    btn.dataset.mode = mode;
    draw(mode, !!shown);          // 第一次只落位；之后切模式（点按 / 别处切）才做变形过渡
  });
}

function unmount() {
  if (unsub) { try { unsub(); } catch (err) { /* 退订失败不影响拆卡 */ } unsub = null; }
  if (raf) { cancelAnimationFrame(raf); raf = 0; }
  if (btn) btn.onclick = null;
  btn = null;
  shown = null;
}

G.musicMode = { mount: mount, unmount: unmount };
})(window.Garden);