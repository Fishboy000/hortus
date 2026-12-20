window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 左树拖拽：成为子项 / 行间插位 / 拖到空白上移一级。只有节点行归这里（附件行 .att-inline-row
// 走 attachdrag.js：它只改归属）；落位算账在 treedrop.js，这里只管事件、命中与视觉。位移过
// 5px 才算拖拽，否则还是原来的点击；Esc / 失焦 / 指针取消都能收摊，收摊后吞掉紧跟着的那一次
// click，免得松手顺带把节点选中或进入。多选：拖选中行整组搬（drag.nodes 有值），否则只搬它自己。

const store = G.store;
const { el } = G.ui;

const THRESHOLD = 5;       // 桌面端位移阈值：不越过它仍按点击处理
const TOUCH_THRESHOLD = 14; // 手机端长按菜单后的拖拽阈值：过滤长按等待时的手指抖动
const EDGE = 24;           // 指针进入容器上下 24px 内开始自动滚动
const STEP = 16;           // 每帧滚动像素
const OPEN_DELAY = 700;    // 悬停折叠父节点多久自动展开

let drag = null;
let touchLock = null;

function isMobile() {
  return document.documentElement.dataset.host === 'mobile';
}

/* ---------------- 挂载 ---------------- */
function attach(row, node) {
  if (!node) return;
  // 手机端不挂桌面那套 5px 即刻起拖：改走 mobile-tree 的长按弹菜单 → 不松手继续移动才拖
  if (isMobile()) return;
  row.addEventListener('pointerdown', (event) => onDown(event, row, node));
}

/* 手机端长按到点、右键菜单弹出后调用：先待命，手指继续移动过 TOUCH_THRESHOLD 才真正起拖 */
function arm(row, node, x, y) {
  if (!isMobile() || !row || !node) return false;
  if (store.get().activeTags.length) return false;      // 标签筛选态：跨层结果顺序无意义
  if ((store.get().filterQ || '').trim()) return false; // 过滤态：藏起来的行不代表真实位置
  if (drag) endDrag();
  bindWindow();
  drag = {
    node, row, nodes: groupOf(node), sx: x, sy: y, x, y,
    active: false, armed: true, zone: null, layer: null, ghost: null, line: null, hint: null,
    intoRow: null, raf: 0, openTimer: 0,
  };
  lockTouch();                                           // 菜单已开：后续 touchmove 不许页面滚动抢手势
  return true;
}

function lockTouch() {
  if (touchLock) return;
  touchLock = (event) => {
    if (!drag || (!drag.armed && !drag.active)) return;
    if (event.cancelable && event.preventDefault) event.preventDefault();
  };
  window.addEventListener('touchmove', touchLock, { passive: false });
}

function unlockTouch() {
  if (!touchLock) return;
  window.removeEventListener('touchmove', touchLock, { passive: false });
  touchLock = null;
}

function isDragging() {
  return !!(drag && drag.active);
}

function onDown(event, row, node) {
  if (event.button !== 0) return;                      // 只认左键
  if (event.target.closest('.chev')) return;            // 点箭头是展开，不是拖
  if (event.target.closest('.node-rename')) return;     // 行内改名输入中，别抢指针
  if (store.get().activeTags.length) return;            // 标签筛选态：结果是跨层的，顺序无意义
  if ((store.get().filterQ || '').trim()) return;       // 过滤态：藏起来的行不代表真实位置
  bindWindow();
  drag = {
    node, row, nodes: groupOf(node), sx: event.clientX, sy: event.clientY,
    x: event.clientX, y: event.clientY,
    active: false, armed: false, zone: null, layer: null, ghost: null, line: null, hint: null,
    intoRow: null, raf: 0, openTimer: 0,
  };
}

/* 要拖的那一组：拖的是选中行就整组，拖的是别的行就只搬它自己（nodemulti.dragSet 定） */
function groupOf(node) {
  const ids = G.nodemulti ? G.nodemulti.dragSet(node) : [node.id];
  const nodes = ids.map((id) => store.nodeOf(id)).filter(Boolean);
  return nodes.length > 1 ? nodes : null;
}

function bindWindow() {
  window.addEventListener('pointermove', onMove, true);
  window.addEventListener('pointerup', onUp, true);
  window.addEventListener('pointercancel', onCancel, true);
  window.addEventListener('blur', onCancel);
}

function unbindWindow() {
  window.removeEventListener('pointermove', onMove, true);
  window.removeEventListener('pointerup', onUp, true);
  window.removeEventListener('pointercancel', onCancel, true);
  window.removeEventListener('blur', onCancel);
  document.removeEventListener('keydown', onKey, true);
}

/* ---------------- 拖拽过程 ---------------- */
function onMove(event) {
  if (!drag) return;
  drag.x = event.clientX;
  drag.y = event.clientY;
  if (!drag.active) {
    const limit = drag.armed ? TOUCH_THRESHOLD : THRESHOLD;
    if (Math.abs(drag.x - drag.sx) <= limit && Math.abs(drag.y - drag.sy) <= limit) return;
    startDrag();
  }
  event.preventDefault();                               // 拖动中不许选字
  if (G.breadcrumbs) G.breadcrumbs.hover(drag.x, drag.y);    // 压到 … 就展开祖先，面板行也算落点
  paint(zoneAt(drag.x, drag.y));
  place();
}

function startDrag() {
  drag.active = true;
  drag.armed = false;
  G.ctxmenu.close();
  if (G.hovercard) G.hovercard.hide();
  document.body.classList.add('td-dragging');
  if (!drag.nodes && G.nodemulti) G.nodemulti.only(drag.node.id);   // 拖未选中的行：先收窄到它
  drag.layer = el('div', 'td-layer');
  drag.ghost = ghostOf(drag.row);
  drag.line = el('div', 'td-line');
  drag.hint = el('div', 'td-hint');
  drag.layer.append(drag.ghost, drag.line, drag.hint);
  document.body.appendChild(drag.layer);
  document.addEventListener('keydown', onKey, true);
  markSources();
  drag.raf = requestAnimationFrame(tick);
}

/* 整组的源行一起淡出；行是每次 renderTree 重建的，所以按 id 现查，不留旧引用 */
function markSources() {
  const treeEl = treeOf();
  if (!treeEl) return;
  for (const each of drag.nodes || [drag.node]) {
    const row = treeEl.querySelector(`.node[data-id="${each.id}"]`);
    if (row) row.classList.add('td-src');
  }
}

/* 幽灵行：克隆一份 DOM 跟着指针走（cloneNode 不带事件监听，安全） */
function ghostOf(row) {
  const ghost = row.cloneNode(true);
  ghost.classList.add('td-ghost');
  ghost.classList.remove('active', 'td-src', 'sel');
  ghost.style.width = `${row.getBoundingClientRect().width}px`;
  if (drag.nodes) ghost.appendChild(el('span', 'td-count', `${drag.nodes.length} 项`));
  return ghost;
}

/* 边缘自动滚动：树是 overflow-y:auto，滚动后落点必须重算 */
function tick() {
  if (!drag || !drag.active) return;
  const treeEl = treeOf();
  if (treeEl) {
    const rect = treeEl.getBoundingClientRect();
    let dy = 0;
    if (drag.y < rect.top + EDGE) dy = -STEP;
    else if (drag.y > rect.bottom - EDGE) dy = STEP;
    if (dy) {
      treeEl.scrollTop += dy;
      paint(zoneAt(drag.x, drag.y));
    }
  }
  drag.raf = requestAnimationFrame(tick);
}

function place() {
  drag.ghost.style.left = `${drag.x + 12}px`;
  drag.ghost.style.top = `${drag.y + 10}px`;
  drag.hint.style.left = `${drag.x + 12}px`;
  drag.hint.style.top = `${drag.y + 44}px`;
}

/* ---------------- 命中判定：交给 treedrop ---------------- */
function treeOf() {
  return document.getElementById('tree');
}

function zoneAt(x, y) {
  if (drag.nodes) return G.treedrop.zoneAtGroup(treeOf(), drag.nodes, x, y);
  return G.treedrop.zoneAt(treeOf(), drag.node, x, y);
}

/* ---------------- 落点视觉 ---------------- */
function paint(zone) {
  clearPaint();
  if (!drag) return;
  drag.zone = zone;
  if (!zone) return;
  if (!zone.valid) {
    document.body.classList.add('td-no-drop');
    return;
  }
  if (zone.kind === 'blank') return paintBlank();
  if (zone.kind === 'child') return paintInto(zone.row);
  if (zone.kind === 'crumb') return paintInto(zone.row, zone.name);
  return paintLine(zone);
}

function paintBlank() {
  const first = drag.nodes ? drag.nodes[0] : drag.node;
  const parent = store.get().parentOf.get(first.id);
  const up = parent === undefined || parent === null ? null : store.get().parentOf.get(parent);
  const node = up === undefined || up === null ? null : store.nodeOf(up);
  drag.hint.textContent = `移到「${node && node.name ? node.name : '根目录'}」`;
  drag.hint.classList.add('wide');
}

function paintInto(row, name) {
  row.classList.add('td-into');
  drag.intoRow = row;
  drag.hint.textContent = `移入「${name || row.dataset.name || '目标'}」`;
  if (!name) armOpen(row);                              // 面包屑不展开，悬停自动展开只对树行
}

function paintLine(zone) {
  const rect = zone.row.getBoundingClientRect();
  const pad = parseFloat(getComputedStyle(zone.row).paddingLeft) || 8;
  const left = rect.left + pad + 20;                    // 线从图标左缘起，视觉上就是「这一级」
  drag.line.style.left = `${left}px`;
  drag.line.style.width = `${Math.max(rect.right - left - 8, 24)}px`;
  drag.line.style.top = `${(zone.kind === 'before' ? rect.top : rect.bottom) - 1}px`;
  drag.line.classList.add('on');
  drag.hint.textContent = `插到「${zone.row.dataset.name || '那一行'}」${zone.kind === 'before' ? '之前' : '之后'}`;
}

function clearPaint() {
  if (!drag) return;
  clearTimeout(drag.openTimer);
  drag.openTimer = 0;
  if (drag.intoRow) drag.intoRow.classList.remove('td-into');
  drag.intoRow = null;
  if (drag.line) drag.line.classList.remove('on');
  if (drag.hint) {
    drag.hint.textContent = '';
    drag.hint.classList.remove('wide');
  }
  document.body.classList.remove('td-no-drop');
}

/* 悬停在折叠的父节点上自动展开，才能一路拖进多层 */
function armOpen(row) {
  clearTimeout(drag.openTimer);
  const id = Number(row.dataset.id);
  if (!row.querySelector('.count')) return;             // 没有子节点，展开也白搭
  if (G.sidebar.isExpanded(id)) return;
  drag.openTimer = setTimeout(() => {
    if (!drag || !drag.active) return;
    G.sidebar.expandNode(id);
    G.appside.renderTree();                              // 重画后 resync 会重新贴回拖拽态
  }, OPEN_DELAY);
}

/* ---------------- 收尾 ---------------- */
function onUp() {
  if (!drag) return;
  const active = drag.active;
  const zone = drag.zone;
  const node = drag.node;
  const nodes = drag.nodes;
  const ids = (nodes || [node]).map((each) => each.id);
  endDrag();
  if (!active) return;                                   // 没越过阈值：这是点击，原样交给 click
  swallowClick();
  const plan = nodes ? G.treedrop.planGroup(zone, nodes) : G.treedrop.planOf(zone, node);
  // 落位统一交给 movecommit：搬完清多选、重拉树、重画、toast，四步一条不漏
  if (plan) G.movecommit.run(ids, plan.parentId, plan.index, plan.message).catch(() => null);
}

function onCancel() {
  if (!drag) return;
  const active = drag.active;
  endDrag();
  if (active) swallowClick();
}

function onKey(event) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  event.stopPropagation();                               // 别让 app-keys 的「返回上一级」跟着执行
  onCancel();
}

/* 拖动收摊后紧跟着的那一次 click/dblclick 要吞掉（否则顺带选中或进入） */
function swallowClick() {
  const stop = (event) => {
    event.stopPropagation();
    event.preventDefault();
  };
  document.addEventListener('click', stop, true);
  document.addEventListener('dblclick', stop, true);
  window.setTimeout(() => {
    document.removeEventListener('click', stop, true);
    document.removeEventListener('dblclick', stop, true);
  }, 0);
}

function endDrag() {
  clearPaint();
  unlockTouch();
  unbindWindow();
  if (drag) window.cancelAnimationFrame(drag.raf);
  document.querySelectorAll('.td-src').forEach((row) => row.classList.remove('td-src'));
  if (drag && drag.layer) drag.layer.remove();
  document.body.classList.remove('td-dragging');
  document.body.classList.remove('td-no-drop');
  if (G.breadcrumbs) G.breadcrumbs.close();
  drag = null;
}

/* 树被重画后（悬停自动展开会走到这里）重新贴回源行标记；源行已不在视野就收摊 */
function resync() {
  if (!drag || !drag.active) return;
  const treeEl = treeOf();
  const row = treeEl ? treeEl.querySelector(`.node[data-id="${drag.node.id}"]`) : null;
  if (!row) {
    onCancel();
    return;
  }
  drag.row = row;
  markSources();
  paint(zoneAt(drag.x, drag.y));
}

function abort() {
  if (drag) onCancel();
}

G.treedrag = { attach, arm, isDragging, resync, abort };
})(window.Garden);
