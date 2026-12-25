window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图片 lightbox：遮罩 + 原图 + 滚轮缩放 + 拖拽 + ←→ 同节点连续切换 + Esc 关闭。
// 数据由调用方给 [{id, name}]，图片流走同源的 /attachment/<id>（Range 由服务端处理）。

const { el } = G.ui;
const MIN_SCALE = 1;
const MAX_SCALE = 5;

let mask = null;
let dim = null;
let img = null;
let bar = null;
let list = [];
let index = 0;
let scale = 1;
let tx = 0;
let ty = 0;
let drag = null;
let prevBtn = null;
let nextBtn = null;
let onApplied = null;

function open(items, at) {
  list = (items || []).filter((item) => item && item.id);
  if (!list.length) return;
  close();
  index = Math.max(0, Math.min(Number(at) || 0, list.length - 1));
  build();
  show();
}

function isOpen() {
  return !!mask;
}

function build() {
  /* 压暗层独立于灯箱容器，z 在桌宠之下（见 lightbox.css .lb-dim）；点背景 = 关闭 */
  dim = el('div', 'lb-dim');
  dim.addEventListener('click', (event) => { if (event.target === dim) close(); });
  document.body.appendChild(dim);
  mask = el('div', 'lb-mask');
  const stage = el('div', 'lb-stage');
  img = el('img', 'lb-img');
  img.alt = '';
  img.addEventListener('error', markFailed);
  stage.appendChild(img);
  bar = el('div', 'lb-bar');
  const closeBtn = el('button', 'lb-close');
  G.icons.fill(closeBtn, 'close', 20);
  closeBtn.title = '关闭（Esc）';
  closeBtn.addEventListener('click', close);
  prevBtn = nav('chevron-left', -1, 'lb-prev');
  nextBtn = nav('chevron-right', 1, 'lb-next');
  mask.append(closeBtn, prevBtn, stage, nextBtn, bar);
  document.body.appendChild(mask);
  stage.addEventListener('click', (event) => {
    if (event.target === stage && scale === 1) close();
  });
  stage.addEventListener('wheel', onWheel, { passive: false });
  stage.addEventListener('mousedown', startDrag);
  window.addEventListener('mousemove', onDrag);
  window.addEventListener('mouseup', endDrag);
  document.addEventListener('keydown', onKey, true);
}

function nav(icon, delta, cls) {
  const btn = el('button', `lb-nav ${cls}`);
  G.icons.fill(btn, icon, 26);
  btn.setAttribute('aria-label', delta < 0 ? '上一张' : '下一张');
  btn.addEventListener('click', () => go(delta));
  return btn;
}

function show() {
  const item = list[index];
  if (!item) return;
  img.classList.remove('failed');
  img.src = `/attachment/${encodeURIComponent(item.id)}`;
  bar.textContent = `${item.name || '(未命名)'} · ${index + 1}/${list.length}`;
  scale = 1;
  tx = 0;
  ty = 0;
  applyTransform();
  const many = list.length > 1;              // 单图不给箭头，点了也没意义
  prevBtn.hidden = nextBtn.hidden = !many;
}

function markFailed() {
  if (!mask) return;
  img.classList.add('failed');               // 藏掉破图图标，别让人以为界面坏了
  // 三种可能在界面上长得一模一样：文件搬走/删了、记录指错了、NTFS ACL 拒绝当前账户
  // 读取（实测见 tools/attachment_readcheck.py）。文案别只咬定「被移动或删除」。
  bar.textContent = `${bar.textContent} · 读不出来（文件可能已移动/删除，或被系统拒绝读取）`;
}

function go(delta) {
  if (list.length < 2) return;
  index = (index + delta + list.length) % list.length;
  show();
}

function applyTransform() {
  if (!img) return;
  img.style.transform = `translate(${tx}px, ${ty}px) scale(${scale})`;
  img.classList.toggle('zoomed', scale > 1);
}

function onWheel(event) {
  event.preventDefault();
  scale = Math.max(MIN_SCALE, Math.min(MAX_SCALE, scale + (event.deltaY < 0 ? 0.25 : -0.25)));
  if (scale === MIN_SCALE) {
    tx = 0;
    ty = 0;
  }
  applyTransform();
}

function startDrag(event) {
  if (scale <= 1 || event.button !== 0) return;
  event.preventDefault();
  drag = { x: event.clientX, y: event.clientY, tx, ty };
  mask.classList.add('dragging');
}

function onDrag(event) {
  if (!drag) return;
  tx = drag.tx + event.clientX - drag.x;
  ty = drag.ty + event.clientY - drag.y;
  applyTransform();
}

function endDrag() {
  drag = null;
  if (mask) mask.classList.remove('dragging');
}

function onKey(event) {
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();     // 灯箱自己吃掉 Esc，别让 app-keys 的「返回上一级」跟着跳
    close();
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault();
    go(-1);
  } else if (event.key === 'ArrowRight') {
    event.preventDefault();
    go(1);
  }
}

function close() {
  document.removeEventListener('keydown', onKey, true);
  window.removeEventListener('mousemove', onDrag);
  window.removeEventListener('mouseup', endDrag);
  if (dim) dim.remove();
  if (mask) mask.remove();
  dim = null;
  mask = null;
  img = null;
  bar = null;
  drag = null;
  if (onApplied) onApplied();
}

G.lightbox = { open, close, isOpen, setOnClose: (fn) => { onApplied = fn; } };
})(window.Garden);
