window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 反馈气泡：普通 toast 与带单按钮的 actionToast。定时器 / 清理函数只在本模块内共享。

let toastTimer = 0;
let toastCleanup = null;

function toast(message, ms = 1600) {
  const node = document.getElementById('toast');
  if (!node) return;
  if (toastCleanup) toastCleanup();
  node.classList.remove('action');
  node.textContent = message;
  node.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove('show'), Number(ms) || 1600);
}

function createFuse(ms) {
  const fuse = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  fuse.setAttribute('class', 'toast-fuse');
  fuse.style.setProperty('--fuse-ms', `${ms}ms`);
  const rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
  rect.setAttribute('pathLength', '1');
  rect.setAttribute('x', '1');
  rect.setAttribute('y', '1');
  rect.setAttribute('rx', '7');
  fuse.append(rect);
  return { fuse, rect };
}

function fuseTimer(ms, onDone) {
  let remain = ms;
  let started = Date.now();
  let running = true;
  let done = false;
  let timer = 0;

  const hide = () => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    onDone();
  };
  const start = () => {
    if (done || running) return;
    running = true;
    started = Date.now();
    timer = window.setTimeout(hide, remain);
  };
  const pause = () => {
    if (done || !running) return;
    running = false;
    clearTimeout(timer);
    remain -= Date.now() - started;
  };
  const cleanup = () => { done = true; clearTimeout(timer); };
  timer = window.setTimeout(hide, ms);
  return { start, pause, cleanup };
}

function buildActionButton(o, ms) {
  const btn = G.ui.el('button', 'toast-act', o.label || '撤销');
  btn.type = 'button';
  const { fuse, rect } = createFuse(ms);
  btn.append(fuse);
  return { btn, rect };
}

function wireActionNode(node, btn, rect, timer, onAction) {
  const start = () => { timer.start(); rect.style.animationPlayState = 'running'; };
  const pause = () => { timer.pause(); rect.style.animationPlayState = 'paused'; };
  const detach = () => {
    node.removeEventListener('mouseenter', pause);
    node.removeEventListener('mouseleave', start);
  };
  btn.addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    timer.cleanup();
    detach();
    node.classList.remove('show', 'action');
    toastCleanup = null;
    if (typeof onAction === 'function') onAction();
  });
  node.addEventListener('mouseenter', pause);
  node.addEventListener('mouseleave', start);
  return { detach };
}

/* 带一个动作按钮的气泡：移动后的「撤销」走这里。
   倒计时参考保险丝：描边只绕在按钮外圈，悬停暂停（线的动画与自动关闭一起停），
   移开继续；prefers-reduced-motion 下 CSS 关掉动画，仍按同一时长关闭。 */
function actionToast(opts) {
  const o = opts || {};
  const node = document.getElementById('toast');
  if (!node) return;
  if (toastCleanup) toastCleanup();
  clearTimeout(toastTimer);
  const ms = Math.max(2000, Number(o.duration) || 3000);
  node.textContent = '';
  node.classList.remove('show');
  node.classList.add('action');

  const msg = G.ui.el('span', 'toast-msg', o.message || '');
  const { btn, rect } = buildActionButton(o, ms);
  node.append(msg, btn);
  node.classList.add('show');

  const timer = fuseTimer(ms, () => {
    wire.detach();
    node.classList.remove('show', 'action');
    toastCleanup = null;
    window.setTimeout(() => {
      if (!node.classList.contains('show')) node.textContent = '';
    }, 220);
  });
  const wire = wireActionNode(node, btn, rect, timer, o.onAction);
  toastCleanup = () => { timer.cleanup(); wire.detach(); };
  timer.start();
}

G.ui = G.ui || {};
G.ui.toast = toast;
G.ui.actionToast = actionToast;
})(window.Garden);
