/* 桌宠 · 被遮挡时跑到边缘探头 —— 「歪头偷看」（12-23）
   用户：对账面板 / 灯箱这类盖在桌宠上面的「窗口 / 素材」把她的位置遮住时，
   她跑到遮挡物边缘，半身藏在边后，播一次「歪头偷看」；播完走出来到旁边回待机。

   素材：web/assets/pet/歪头偷看.webm（640×360 · 24fps · 4.04s / 97 帧）。
   角色朝画面左侧偏：站在遮挡物左缘用原生素材（脸朝左、探头朝外）；
   站在右缘用镜像（setFace(+1)）朝右探头。播完朝探头那一侧走出来（完全离开遮挡物、
   留 outGap 空隙）直接回待机 —— 不另播收尾动作，后续小动作交给待机掷骰链自己刷新。
   走出来的步态与秋千组合同一条跑位链：复用 `pet-summon.toWander(dest, null, after)`
   （`run_crab` 螃蟹走路，非工作自然配比档 pet-timing::WANDER_PACE：普通跑 195px/s·2.20×，
   收脚后回待机）。
   12-23 修：之前走完探头用 `run_float` 1× + 手写匀速 `walkTick` 平移，漂浮踏步看不出迈步、
   观感像「诡异的平移」；改为和秋千一样的 toWander，不再手写位移动画/速度。

   节奏与闸门（用户 12-23 定）：
     · 遮挡物出现后先等 3 秒（delayMs）再动身；这 3 秒内遮挡没了就什么都不做；
     · 起跑后进入 3 分钟冷却（coolMs）；
     · 跑动途中遮挡物关掉 → 到站不放动画，自然收脚停下去待机；
     · 同一遮挡元素只探一次；遮挡解除后复位（冷却期内再被遮也不探）；
     · 只在闲时触发：curState==='idle' && phase==='none' && 没 eventLock / 没拖拽；
     · 跑位复用 pet-summon.toWander(dest, null, after)，整段状态占 curState='peek'（走位中短暂为 wander）。 */

window.Garden = window.Garden || {};
(function (G) {
'use strict';

/* 会压在桌宠(93)上面的「窗口 / 素材」：对账窗口、菜单对话框、灯箱图片。
   设置遮罩(90) / 园丁抽屉(81) / 面板(70) 都在桌宠下面，挡不住她，不列。 */
const OCCLUDERS = ['.aa', '.ctxdlg', '.lb-img'];

const P = {
  key: '歪头偷看',
  end: 96,             // 97 帧（4.04s）收尾
  hide: 0.5,           // 藏进遮挡物后面的身宽比例
  minOverlap: 0.22,    // 遮挡物压住她盒子面积 ≥ 22% 才算被遮住
  tickMs: 200,
  delayMs: 3000,       // 遮挡物出现后先等 3 秒再起跑
  coolMs: 180000,      // 探头冷却 3 分钟（从起跑算）
  outGap: 10,          // 走出来后与遮挡物边缘留的空隙
  watchMs: 6500,       // 探头播放兜底（4.04s 素材 + 余量）
};

function S() { return G.pet.S; }
function M() { return G.pet.motion; }

let timer = 0;
let peekedEl = null;     // 本次遮挡里已经探过头的元素；遮挡物消失才复位
let coverEl = null;      // 本轮连续遮挡的元素与起始时刻（给 3 秒延迟用）
let coverAt = 0;
let lastPeekAt = -1e9;
let token = 0;

function petRect() {
  const el = G.pet.el();
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return r.width >= 4 && r.height >= 4 ? r : null;
}

function shownRect(el) {
  if (!el || !el.isConnected) return null;
  const cs = getComputedStyle(el);
  if (cs.display === 'none' || cs.visibility === 'hidden') return null;
  const r = el.getBoundingClientRect();
  return r.width >= 4 && r.height >= 4 ? r : null;
}

function overlap(a, b) {
  const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
  const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
  return w > 0 && h > 0 ? w * h : 0;
}

function occluderRects() {
  const out = [];
  OCCLUDERS.forEach((sel) => {
    document.querySelectorAll(sel).forEach((el) => {
      const rect = shownRect(el);
      if (rect) out.push({ el, rect });
    });
  });
  return out;
}

/* 当前压住她的遮挡物（取重叠面积最大的那个）；没被遮住返回 null。 */
function coverNow() {
  const pr = petRect();
  if (!pr) return null;
  const area = pr.width * pr.height;
  let best = null;
  occluderRects().forEach((c) => {
    const ov = overlap(pr, c.rect);
    if (ov / area < P.minOverlap) return;
    if (!best || ov > best.ov) best = { el: c.el, rect: c.rect, ov };
  });
  return best;
}

/* 候选落点：身体藏 hide 比例在遮挡物左缘 / 右缘后面（越出窗口可站范围的作废），
   返回离她现在最近的可行点。左缘用原生朝左探头，右缘镜像朝右探头。 */
function targetFor(rect) {
  const app = G.pet.appSize();
  const s = G.pet.scaleOf ? G.pet.scaleOf() : 1;
  const pw = G.pet.PET_W * s;
  const here = G.pet.pos();
  const top = G.pet.clampY(here.top);
  const hide = pw * P.hide;
  const cx = here.left + pw / 2;
  const cands = [
    { side: 'left', left: rect.left - (pw - hide), face: M().NATIVE_FACE, edge: rect.left },
    { side: 'right', left: rect.right - hide, face: -M().NATIVE_FACE, edge: rect.right },
  ];
  let best = null;
  cands.forEach((c) => {
    if (c.left < 2 || c.left > app.w - pw - 2) return;
    const d = Math.abs(c.left + pw / 2 - cx);
    if (!best || d < best.d) best = { left: c.left, top, face: c.face, side: c.side, edge: c.edge, pw, d };
  });
  return best;
}

/* 探头播完往探头那一侧走出来：完全离开遮挡物、留 outGap 空隙；窗口内站不开返回 null。 */
function outDest(t) {
  const app = G.pet.appSize();
  const left = t.side === 'left' ? t.edge - P.outGap - t.pw : t.edge + P.outGap;
  if (left < 2 || left > app.w - t.pw - 2) return null;
  return { left, top: G.pet.clampY(t.top) };
}

function canStart() {
  const s = S();
  if (!s || !s.ready) return false;
  if (s.curState !== 'idle' || s.phase !== 'none' || s.eventLock || s.dragging) return false;
  return !!(G.pet.summon && G.pet.assets && M());
}

/* 探头播完：遮挡物还在 → 用和秋千同一条 toWander 跑位（run_crab 螃蟹走路，自然配比档，
   不传 pace）走到完全露出；收脚后直接待机。遮挡物已关 / 窗口里站不开 → 直接回待机。 */
function walkOut(t) {
  G.pet.clearTimers();
  if (!coverNow()) { G.pet.react.toIdle(true); return; }
  const d = outDest(t);
  if (!d) { G.pet.react.toIdle(true); return; }
  const from = G.pet.pos();
  const dist = Math.hypot(d.left - from.left, d.top - from.top);
  if (dist < 2) { G.pet.react.toIdle(true); return; }
  const wtok = ++token;
  /* toWander 只接干净待机：先把 peek 让出来（wander 期间点击/拖拽/菜单照样能接管）。 */
  S().curState = 'idle';
  G.pet.setPhase('none');
  G.pet.log('🙈 探头结束 → run_crab 走出来 (' + Math.round(d.left) + ',' + Math.round(d.top) + ')');
  const ok = G.pet.summon.toWander(d, null, function () {
    if (wtok !== token) return;
    G.pet.react.toIdle(true);
  });
  if (!ok) G.pet.react.toIdle(true);
}

function playPeek(t, tok) {
  G.pet.assets.ensureBlob(P.key).then(() => {
    if (tok !== token || S().curState !== 'peek') return;
    M().playRange(P.key, 0, P.end, 1, () => {
      if (tok !== token || S().curState !== 'peek') return;
      walkOut(t);
    });
  });
}

/* 到站（收脚完）：遮挡物中途关了 → 不放动画，自然停下去待机。 */
function arrive(t) {
  if (S().curState !== 'wander') return;
  if (!coverNow()) {
    G.pet.log('🙈 到站时遮挡已撤 → 不放动画，自然回待机');
    G.pet.react.toIdle(true);
    return;
  }
  S().curState = 'peek';
  G.pet.setPhase('none');
  G.pet.clearTimers();
  M().setFace(t.face);
  const tok = ++token;
  G.pet.log('🙈 探头：站在遮挡物' + (t.side === 'left' ? '左' : '右') + '缘 → ' + P.key);
  G.pet.later(() => {
    if (tok !== token || S().curState !== 'peek') return;
    G.pet.log('🙈 探头收尾兜底：回调没来，强制回待机');
    G.pet.react.toIdle(true);
  }, P.watchMs);
  playPeek(t, tok);
}

function start(c) {
  const t = targetFor(c.rect);
  if (!t) {
    G.pet.log('🙈 被遮挡但遮挡物两边都站不开（太宽）→ 本轮不探头');
    peekedEl = c.el;
    return false;
  }
  const here = G.pet.pos();
  if (!G.pet.summon.toWander({ left: t.left, top: t.top }, null, () => arrive(t))) return false;
  peekedEl = c.el;
  lastPeekAt = performance.now();
  G.pet.log('🙈 被遮挡 → 跑到遮挡物' + (t.side === 'left' ? '左' : '右') + '缘探头（'
    + Math.round(Math.hypot(t.left - here.left, t.top - here.top)) + 'px）');
  return true;
}

function tick() {
  if (document.hidden) return;
  const c = coverNow();
  const now = performance.now();
  if (!c) { coverEl = null; coverAt = 0; peekedEl = null; return; }
  if (c.el !== coverEl) { coverEl = c.el; coverAt = now; }
  if (c.el === peekedEl || now - coverAt < P.delayMs) return;
  if (now - lastPeekAt < P.coolMs || !canStart()) return;
  start(c);
}

function boot() {
  if (timer) return;
  timer = setInterval(tick, P.tickMs);
  G.pet.log('🙈 遮挡探头已就绪（' + OCCLUDERS.join(' / ') + '，延迟 ' + P.delayMs / 1000 + 's，冷却 ' + P.coolMs / 60000 + 'min）');
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
else boot();

G.pet.peek = {
  OCCLUDERS, P, tick, coverNow, targetFor, outDest,
  state: () => ({
    peeked: peekedEl ? (peekedEl.className || 'el') : null,
    curState: S() ? S().curState : '',
    phase: S() ? S().phase : '',
    lastPeekAt,
    cooling: performance.now() - lastPeekAt < P.coolMs,
  }),
};

})(window.Garden);