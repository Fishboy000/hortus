window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 手机端右侧反链抽屉（M25）：交互对齐左树抽屉——
//   关着：手指落在右缘 EDGE 内向左划 → 右栏跟手拉出，遮罩同步变深；松手位移过 1/3 宽或速度够 → 展开，否则回弹。
//   开着：手指在右栏面上向右划 → 跟手收起；松手过 1/4 宽或速度够 → 收起，否则弹回。
//   点遮罩 / 栏内 » / 点反链或大纲条目跳转 → 收起。竖向为主的滑动让给右栏内滚动；
//   设置 / 园丁浮层或左树抽屉开着时不抢手势；右栏打开时左缘抽屉也暂停响应（mobile.js 互斥）。
// 开关状态仍以 rightpanel.js 的 rpCollapsed 为唯一事实源，展开类 mrpanel-open 由 rpcollapse.paintMobileBtn 同步。

const EDGE = 24;
let wired = false;
let drag = null;

function isMobile() {
  return document.documentElement.dataset.host === 'mobile';
}

function isOpen() {
  return document.documentElement.classList.contains('mrpanel-open');
}

function overlayOpen() {
  if (G.settings && G.settings.isOpen && G.settings.isOpen()) return true;
  if (G.gardener && G.gardener.isOpen && G.gardener.isOpen()) return true;
  return false;
}

function touchPoint(event) {
  const t = (event.touches && event.touches[0]) || (event.changedTouches && event.changedTouches[0]);
  return t ? { x: t.clientX, y: t.clientY } : null;
}

function buildMask() {
  const app = document.querySelector('.app');
  if (!app || document.getElementById('mrpanelMask')) return;
  const mask = document.createElement('div');
  mask.id = 'mrpanelMask';
  mask.className = 'mrpanel-mask';
  app.appendChild(mask);
}

function onTouchStart(event) {
  if (!drag) { startDrag(event); return; }
  if (event.touches && event.touches.length > 1) cancelDrag();
}

function startDrag(event) {
  if (!isMobile() || drag) return;
  if (!event.touches || event.touches.length !== 1) return;
  if (overlayOpen()) return;
  const html = document.documentElement;
  if (html.classList.contains('mdrawer-open')) return;
  const panel = document.getElementById('rightPanel');
  if (!panel || !panel.getClientRects().length) return;
  const p = touchPoint(event);
  if (!p) return;
  const w = panel.offsetWidth || Math.min(window.innerWidth * 0.76, 360);
  if (isOpen()) {
    if (panel.contains(event.target)) {
      drag = { mode: 'close', sx: p.x, sy: p.y, lastX: p.x, lastT: Date.now(), vx: 0, w, moved: false, dx: 0 };
    }
    return;
  }
  if (p.x < window.innerWidth - EDGE) return;
  drag = { mode: 'open', sx: p.x, sy: p.y, lastX: p.x, lastT: Date.now(), vx: 0, w, moved: false, dx: 0 };
}

function onTouchMove(event) {
  if (!drag) return;
  if (!event.touches || event.touches.length !== 1) return;
  const p = touchPoint(event);
  if (!p) return;
  const dx = p.x - drag.sx;
  const dy = p.y - drag.sy;
  if (drag.mode === 'open') {
    if (dx >= 0) return;
    if (!drag.moved && Math.abs(dy) > Math.abs(dx)) { drag = null; return; }
    stepDrag(event, p, Math.max(-drag.w, dx));
  } else {
    if (dx <= 0) return;
    if (!drag.moved && Math.abs(dy) > Math.abs(dx)) { drag = null; return; }
    stepDrag(event, p, Math.min(drag.w, dx));
  }
}

function stepDrag(event, p, offset) {
  const now = Date.now();
  const dt = now - drag.lastT;
  if (dt > 0) drag.vx = drag.vx * 0.5 + ((p.x - drag.lastX) / dt) * 0.5;
  drag.lastX = p.x;
  drag.lastT = now;
  drag.moved = true;
  drag.dx = offset;
  if (event.cancelable !== false && event.preventDefault) event.preventDefault();
  const panel = document.getElementById('rightPanel');
  const mask = document.getElementById('mrpanelMask');
  const html = document.documentElement;
  html.classList.add('mrpanel-drag');
  if (panel) {
    const shift = drag.mode === 'open' ? drag.w + offset : offset;
    panel.style.transform = 'translateX(' + Math.round(shift) + 'px)';
  }
  if (mask) {
    const progress = drag.mode === 'open' ? -offset / drag.w : offset / drag.w;
    mask.style.opacity = String(Math.max(0, Math.min(1, progress)));
  }
}

function onTouchEnd(event) {
  if (!drag) return;
  finishDrag(false, event);
}

function onTouchCancel() {
  if (!drag) return;
  finishDrag(true, null);
}

function finishDrag(cancelled, event) {
  const st = drag;
  drag = null;
  if (!st || !st.moved) return;
  if (!cancelled && event && event.cancelable && event.preventDefault) event.preventDefault();
  if (!cancelled && event) {
    const p = touchPoint(event);
    if (p) {
      const dt = Date.now() - st.lastT;
      if (dt > 0) st.vx = st.vx * 0.5 + ((p.x - st.lastX) / dt) * 0.5;
    }
  }
  const panel = document.getElementById('rightPanel');
  const mask = document.getElementById('mrpanelMask');
  const html = document.documentElement;
  html.classList.remove('mrpanel-drag');
  if (panel) panel.style.transform = '';
  if (mask) mask.style.opacity = '';
  if (cancelled) return;
  const open = st.mode === 'open'
    ? (-st.dx > st.w * 0.32 || st.vx < -0.35)
    : !(st.dx > st.w * 0.28 || st.vx > 0.35);
  if (G.rightpanel && G.rightpanel.setPanelCollapsed) G.rightpanel.setPanelCollapsed(!open);
}

function cancelDrag() {
  drag = null;
  const html = document.documentElement;
  if (!html || !html.classList) return;
  html.classList.remove('mrpanel-drag');
  const panel = document.getElementById('rightPanel');
  const mask = document.getElementById('mrpanelMask');
  if (panel) panel.style.transform = '';
  if (mask) mask.style.opacity = '';
}

function onClick(event) {
  const target = event.target && event.target.closest ? event.target : null;
  if (!target) return;
  if (target.closest('#mrpanelMask')) { close(); return; }
  if (!isOpen()) return;
  if (target.closest('#rightPanel .bl-item, #rightPanel .rp-item:not(.rp-more)')) close();
}

function onKey(event) {
  if (event.key !== 'Escape' || !isOpen()) return;
  event.preventDefault();
  event.stopPropagation();
  close();
}

function open() {
  if (isOpen()) return;
  if (G.mobile && G.mobile.closeDrawer) G.mobile.closeDrawer();
  if (G.rightpanel && G.rightpanel.setPanelCollapsed) G.rightpanel.setPanelCollapsed(false);
}

function close() {
  if (!isOpen()) return;
  if (G.rightpanel && G.rightpanel.setPanelCollapsed) G.rightpanel.setPanelCollapsed(true);
}

function toggle() {
  if (isOpen()) close(); else open();
}

function init() {
  if (wired) return;
  wired = true;
  if (!isMobile()) return;
  buildMask();
  document.addEventListener('click', onClick);
  document.addEventListener('keydown', onKey, true);
  document.addEventListener('touchstart', onTouchStart, { passive: true });
  document.addEventListener('touchmove', onTouchMove, { passive: false });
  document.addEventListener('touchend', onTouchEnd, { passive: false });
  document.addEventListener('touchcancel', onTouchCancel, { passive: true });
}

G.mobileRpanel = { init, isOpen, open, close, toggle, cancelDrag };
})(window.Garden);