/* 桌宠 · 抚摸粒子（纯视觉层，不参与任何判定）
   从 pet-stroke.js 拆出：判定/状态机是「输入链路」，这里是「渲染链路」，
   两者调用时机不同（前者跟 pointermove，后者跟 rAF），拆开后各自不撞 400 行红线。

   用户 11-22「否掉的是文字提示，鼠标加个小的粒子效果可以」；
   11-23 要「随光标轨迹出现、数量适中」→ 判中开一个短窗，窗内每次 move 按
   gapMs/step 限频冒一颗（不是每判中一次才冒），窗一过粒子自己停。
   11-25 求摸摸事件链（pet-chase-act）接走抚摸时，判定归 hook，但粒子照常刷：
   本模块只认 touch()/move()，不知道 hook 的存在。

   canvas 动态创建挂 .app（不碰 index.html / CSS），坐标与 box() 同为相对 .app 的局部像素，
   pointer-events:none，压在桌宠上方但不吃事件。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

function C() { return G.pet.timing.STROKE; }

let canvas = null, ctx = null, parts = [], raf = 0;
let lastPt = null, petAt = 0;

function fit() {
  const r = canvas.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
  const w = Math.max(1, Math.round(r.width * dpr)), h = Math.max(1, Math.round(r.height * dpr));
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function ensure() {
  if (canvas) return;
  const app = document.querySelector('.app');
  if (!app) return;
  canvas = document.createElement('canvas');
  canvas.id = 'petFx';
  /* --z-pet=93（tokens.css），粒子压在桌宠上方；不吃事件，不影响拖拽/点击/抚摸判定。 */
  canvas.style.cssText = 'position:absolute;left:0;top:0;width:100%;height:100%;' +
    'pointer-events:none;z-index:94';
  app.appendChild(canvas);
  ctx = canvas.getContext('2d');
  window.addEventListener('resize', fit);
  fit();
}

/* x/y 是相对 .app 的局部坐标。 */
function emit(x, y, n) {
  ensure();
  if (!ctx) return;
  const c = C(), heartP = c.fx ? c.fx.heart : .3;
  for (let i = 0; i < n; i++) {
    const a = Math.random() * Math.PI * 2, sp = 10 + Math.random() * 22;
    parts.push({
      x: x + (Math.random() - .5) * 12, y: y + (Math.random() - .5) * 12,
      vx: Math.cos(a) * sp * .7, vy: -20 - Math.random() * 34,
      t: 0, life: .5 + Math.random() * .45, r: 1.4 + Math.random() * 2,
      heart: Math.random() < heartP, c: Math.random() < .5 ? '#e8909a' : '#d7a24a',
    });
  }
  if (parts.length > 90) parts.splice(0, parts.length - 90);
  if (!raf) raf = requestAnimationFrame(step);
}

function step(ts) {
  raf = 0;
  const dt = Math.min(.05, (ts - (step.last || ts)) / 1000);
  step.last = ts;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (let i = parts.length - 1; i >= 0; i--) {
    const p = parts[i]; p.t += dt;
    if (p.t >= p.life) { parts.splice(i, 1); continue; }
    p.x += p.vx * dt; p.y += p.vy * dt; p.vy += 26 * dt;
    const k = p.t / p.life;
    ctx.globalAlpha = Math.max(0, 1 - k * k);
    ctx.fillStyle = p.c;
    if (p.heart) {
      const s = p.r * 1.25;
      ctx.beginPath();
      ctx.moveTo(p.x, p.y + s * .9);
      ctx.bezierCurveTo(p.x - s * 1.8, p.y - s * .4, p.x - s * .7, p.y - s * 1.7, p.x, p.y - s * .6);
      ctx.bezierCurveTo(p.x + s * .7, p.y - s * 1.7, p.x + s * 1.8, p.y - s * .4, p.x, p.y + s * .9);
      ctx.fill();
    } else {
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r * (1 - k * .4), 0, Math.PI * 2); ctx.fill();
    }
  }
  ctx.globalAlpha = 1;
  if (parts.length) raf = requestAnimationFrame(step); else step.last = 0;
}

/* 判中 / hook 判定成立时调：开粒子短窗并重置限频起点。 */
function touch(x, y) {
  petAt = performance.now();
  lastPt = { x: x, y: y, t: petAt };
}

/* 短窗内跟手限频：≥gapMs 且 ≥step 才发一颗 —— 约 22 颗/秒上限。 */
function move(x, y) {
  const f = C().fx || { gapMs: 45, step: 7 };
  const now = performance.now();
  if (!lastPt || (now - lastPt.t >= f.gapMs && Math.hypot(x - lastPt.x, y - lastPt.y) >= f.step)) {
    lastPt = { x: x, y: y, t: now };
    emit(x, y, 1);
  }
}

function inWindow() {
  const f = C().fx || { windowMs: 650 };
  return petAt > 0 && performance.now() - petAt <= f.windowMs;
}

function clear() { petAt = 0; lastPt = null; }

/* 进入抚摸那一瞬的一簇 + 开窗；退出抚摸时只关窗，已冒出的粒子让它们自然飘完。 */
function enter(x, y) { emit(x, y, 7); touch(x, y); }

G.pet.strokeFx = {
  enter: enter, touch: touch, move: move, emit: emit, clear: clear, inWindow: inWindow,
};

})(window.Garden);
