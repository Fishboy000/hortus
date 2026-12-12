window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 面包屑的全链浮层：… 的竖排展开。只管浮层自己的开合、定位与按键，
// 层级链由 crumbchain 提供，选中后回给 breadcrumbs 去导航。

const { el } = G.ui;

let panel = null;
let anchor = null;
let onPick = null;
let onClosed = null;

function isOpen() { return !!panel; }
function panelEl() { return panel; }

function open(anchorEl, items, options) {
  close();
  anchor = anchorEl;
  onPick = options.onPick;
  onClosed = options.onClosed;
  const node = el('div', 'crumb-path');
  node.setAttribute('role', 'menu');
  node.appendChild(el('div', 'cp-head', `完整层级 · ${items.length} 层`));
  items.forEach((item, i) => node.appendChild(pathRow(item, i, options.countOf)));
  node.addEventListener('mouseenter', options.onEnter);
  node.addEventListener('mouseleave', options.onLeave);
  panel = node;
  document.body.appendChild(node);
  place(anchor);
  document.addEventListener('keydown', onKey, true);
  document.addEventListener('mousedown', onDocDown, true);
  document.addEventListener('dragenter', close, true);
}

function pathRow(item, depth, countOf) {
  const row = el('div', `cp-row${item.current ? ' on' : ''}`);
  row.style.setProperty('--d', String(depth));
  if (item.id !== undefined && item.id !== null) row.dataset.id = item.id;
  if (item.wb !== undefined && item.wb !== null) row.dataset.wb = item.wb;
  row.dataset.name = item.name;
  const name = el('span', 'cp-name', item.name);
  name.title = item.name;
  row.appendChild(name);
  const count = item.id !== undefined && item.id !== null ? countOf(item.id) : 0;
  if (count) row.appendChild(el('span', 'cp-n', String(count)));
  if (!item.current) {
    row.addEventListener('click', () => {
      const pick = onPick;
      close();
      if (pick) pick(item);
    });
  }
  return row;
}

/* 贴 … 下方；右边 / 下边不够就翻到另一侧，再夹进视口 */
function place(anchorEl) {
  const r = anchorEl.getBoundingClientRect();
  const w = panel.offsetWidth;
  const h = panel.offsetHeight;
  const left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
  const below = r.bottom + 6;
  const top = below + h > window.innerHeight - 8 ? Math.max(8, r.top - h - 6) : below;
  panel.style.left = `${left}px`;
  panel.style.top = `${top}px`;
}

function close() {
  if (!panel) return;
  panel.remove();
  panel = null;
  anchor = null;
  const cb = onClosed;
  onPick = null;
  onClosed = null;
  document.removeEventListener('keydown', onKey, true);
  document.removeEventListener('mousedown', onDocDown, true);
  document.removeEventListener('dragenter', close, true);
  if (cb) cb();
}

function onKey(event) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  event.stopPropagation();       // 面板吃掉 Esc，别让「返回上一级」跟着跳
  close();
}

function onDocDown(event) {
  if (!panel) return;
  if (panel.contains(event.target)) return;
  if (anchor && anchor.contains(event.target)) return;
  close();
}

G.crumbpath = { open, close, isOpen, panelEl };
})(window.Garden);
