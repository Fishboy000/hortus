window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 设置 → 功能区：功能按钮的唯一目录。已添加 / 未添加分两区，整行右键出菜单：
// 「功能设置」开独立小窗、「移除/添加」改轨道、「使用」执行对应动作。
// 行内不再放按钮；漫游与快捷记录的设置已搬出设置窗口，见 feature-settings.js。

const { el, clear } = G.ui;

let ctx = {};
let list = null;

function mount(host, options) {
  ctx = options || {};
  const wrap = el('div', 'set-group');
  wrap.appendChild(el('div', 'set-label', '功能按钮'));
  wrap.appendChild(el('div', 'set-hint', '右键功能项：功能设置 / 使用 / 移除或添加'));

  list = el('div', 'feature-list');
  wrap.appendChild(list);
  bindCtx(list);
  wrap.appendChild(foot());
  host.appendChild(wrap);
  renderList();
}

function foot() {
  const bar = el('div', 'ft-foot ft-foot-end');
  const reset = el('button', 'ft-reset', '恢复默认');
  reset.type = 'button';
  reset.addEventListener('click', () => {
    G.features.reset();
    afterChange();
  });
  bar.appendChild(reset);
  return bar;
}

/* 已添加的按用户顺序 + 未添加的按注册表顺序，两边各自成区 */
function renderList() {
  if (!list) return;
  clear(list);
  const feat = G.features;
  const on = feat.enabled().map((id) => feat.get(id)).filter(Boolean);
  const off = feat.all().filter((f) => !feat.isOn(f.id));
  list.appendChild(section('已添加到左栏', on, true));
  list.appendChild(section('未添加', off, false));
}

function section(title, items, on) {
  const box = el('div', 'ft-sec');
  const head = el('div', 'ft-sec-head');
  head.appendChild(el('span', 'ft-sec-title', title));
  head.appendChild(el('span', 'ft-sec-count', String(items.length)));
  box.appendChild(head);
  if (!items.length) {
    box.appendChild(el('div', 'ft-empty', on ? '左栏还没有功能按钮' : '全部功能都已添加'));
    return box;
  }
  items.forEach((f, i) => box.appendChild(featureRow(f, on, i)));
  return box;
}

function featureRow(f, on, index) {
  const row = el('div', `ft-row${on ? ' on' : ''}`);
  row.dataset.id = f.id;
  const lead = el('span', 'ft-lead');
  lead.appendChild(el('span', 'ft-idx', on ? String(index + 1) : ''));
  if (on) lead.appendChild(el('span', 'ft-grip', '⠿'));
  row.appendChild(lead);
  const ico = el('span', 'ft-ico');
  G.icons.fill(ico, f.icon, 18);
  row.appendChild(ico);
  row.appendChild(el('span', 'ft-name', f.label));
  row.appendChild(dots(f, row));

  row.title = '右键：功能设置 / 使用 / 移除或添加';
  if (on) bindDrag(row, f);
  return row;
}

/* 行右侧的三点：悬停才显形，点它和右键是同一份菜单（同一个 menuOf，别各写一套）。
   用 opacity 占位而不是 display:none —— 不然按钮显隐会改列宽，鼠标追着按钮跑时行会抖。
   点用文字 `···` 而不是 more 图标：那条 path 的点半径只有 0.75（线宽 1.5），缩到 16px
   后每个点不到 1.5 像素、还吃 faint 色，深色主题下基本看不见。 */
function dots(f, row) {
  const btn = el('button', 'ft-dots', '···');
  btn.type = 'button';
  btn.title = '更多：功能设置 / 使用 / 移除或添加';
  btn.setAttribute('aria-label', `更多：${f.label}`);
  btn.addEventListener('click', (event) => {
    event.stopPropagation();               // 别让点击冒到行上（拖拽/右键的判定都在行上）
    const r = btn.getBoundingClientRect();
    G.ctxmenu.open(menuOf(f), r.left, r.bottom + 2, row);
  });
  return btn;
}

/* 右键与三点共用的菜单内容：改轨道后重画本页；「使用」前先收设置窗口，
   否则漫游 / 快捷面板会被压在设置后面（老「试一下」按钮也是这个顺序）。 */
function menuOf(f) {
  return G.ctxmenuFeature.items(f, { onChanged: afterChange, beforeUse: () => G.settings.close() });
}

/* 右键菜单：命中行高亮 */
function bindCtx(host) {
  G.ctxmenu.bind(host, (event) => {
    const row = event.target.closest('.ft-row[data-id]');
    if (!row || !host.contains(row)) return [];
    const f = G.features.get(row.dataset.id);
    if (!f) return [];
    return { items: menuOf(f), mark: row };
  });
}

/* 任何改动后：重画本页列表 + 通知 app.js 重画轨道 */
function afterChange() {
  renderList();
  if (ctx.onFeaturesChanged) ctx.onFeaturesChanged();
}

/* ---------------- 拖拽调序：抽出跟随 + 其余行让位（仅已添加行可拖） ---------------- */
let drag = null;

function bindDrag(row, f) {
  row.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    if (e.target.closest('button')) return;      // 点按钮就是点按钮，不起拖
    drag = { f, row, sx: e.clientX, sy: e.clientY, active: false, from: -1, to: -1, ghost: null, base: [], h: 0, gx: 0, gy: 0 };
    window.addEventListener('pointermove', onDragMove, true);
    window.addEventListener('pointerup', onDragUp, true);
    window.addEventListener('pointercancel', onDragCancel, true);
    window.addEventListener('keydown', onDragKey, true);
    window.addEventListener('blur', onDragCancel);
  });
}

function addedRows() {
  return Array.prototype.slice.call(list.querySelectorAll('.ft-row.on'));
}

function onDragMove(e) {
  if (!drag) return;
  if (!drag.active) {
    if (Math.abs(e.clientY - drag.sy) < 4 && Math.abs(e.clientX - drag.sx) < 4) return;  // 阈值内仍算点击
    startDrag();
  }
  e.preventDefault();
  drag.ghost.style.left = `${e.clientX - drag.gx}px`;
  drag.ghost.style.top = `${e.clientY - drag.gy}px`;
  const to = dropIndexAt(e.clientY);
  if (to !== drag.to) { drag.to = to; shiftRows(); }
}

function startDrag() {
  const rows = addedRows();
  drag.base = rows.map((r) => {
    const b = r.getBoundingClientRect();
    return { top: b.top, left: b.left, w: b.width, h: b.height };
  });
  drag.h = drag.base[0].h;
  drag.from = rows.indexOf(drag.row);
  drag.to = drag.from;
  // 抓取偏移按按下点算，不用首个 move 事件——指针合并/快速移动时后者已离开按下点，幽灵会跳离光标
  drag.gx = drag.sx - drag.base[drag.from].left;
  drag.gy = drag.sy - drag.base[drag.from].top;
  drag.active = true;

  const g = drag.row.cloneNode(true);
  g.className = 'ft-row on ft-ghost';
  g.style.left = `${drag.base[drag.from].left}px`;
  g.style.top = `${drag.base[drag.from].top}px`;
  g.style.width = `${drag.base[drag.from].w}px`;
  document.body.appendChild(g);
  drag.ghost = g;

  drag.row.classList.add('ft-lift');
  document.body.classList.add('ft-dragging');
  list.classList.add('ft-sorting');
  shiftRows();
}

/* 用起拖时的基准位置算插入位（行已平移，不能再用实时 rect） */
function dropIndexAt(y) {
  const b = drag.base;
  for (let i = 0; i < b.length; i++) {
    if (y < b[i].top + b[i].h / 2) return i;
  }
  return b.length;
}

/* 源行原位隐藏占坑，其余行平移把“洞”挪到插入位 */
function shiftRows() {
  const rows = addedRows();
  const { from, to } = drag;
  rows.forEach((r, i) => {
    if (r === drag.row) return;
    let dy = 0;
    if (to > from && i > from && i < to) dy = -drag.h;
    else if (to < from && i >= to && i < from) dy = drag.h;
    r.style.transform = dy ? `translateY(${dy}px)` : '';
  });
}

function unbindDrag() {
  window.removeEventListener('pointermove', onDragMove, true);
  window.removeEventListener('pointerup', onDragUp, true);
  window.removeEventListener('pointercancel', onDragCancel, true);
  window.removeEventListener('keydown', onDragKey, true);
  window.removeEventListener('blur', onDragCancel);
}

function clearDragChrome() {
  if (drag) return;                       // 已有新一局在拖，别拆它的台
  document.body.classList.remove('ft-dragging');
  if (list) list.classList.remove('ft-sorting');
}

function onDragUp() {
  if (!drag) return;
  const d = drag;
  unbindDrag();
  drag = null;
  if (!d.active) return;
  const from = d.from;
  const final = d.to > from ? d.to - 1 : d.to;
  const same = final === from;
  const g = d.ghost;
  g.classList.add('ft-settle');
  g.style.left = `${d.base[0].left}px`;
  g.style.top = `${d.base[0].top + final * d.h}px`;
  setTimeout(() => {
    if (g.parentNode) g.parentNode.removeChild(g);
    if (same) {
      d.row.classList.remove('ft-lift');
      addedRows().forEach((r) => { r.style.transform = ''; });
    } else {
      G.features.reorder(d.f.id, final);
      afterChange();
    }
    clearDragChrome();
  }, 190);
}

function onDragCancel() {
  if (!drag) return;
  const d = drag;
  unbindDrag();
  drag = null;
  if (!d.active) return;
  const g = d.ghost;
  g.classList.add('ft-settle');
  g.style.left = `${d.base[d.from].left}px`;
  g.style.top = `${d.base[d.from].top}px`;
  addedRows().forEach((r) => { r.style.transform = ''; });
  setTimeout(() => {
    if (g.parentNode) g.parentNode.removeChild(g);
    d.row.classList.remove('ft-lift');
    clearDragChrome();
  }, 190);
}

function onDragKey(e) {
  if (e.key === 'Escape') onDragCancel();
}

G.settings.register({ id: 'feat', label: '功能区', mount });
})(window.Garden);
