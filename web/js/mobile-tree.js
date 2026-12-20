window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 手机端树状栏触控（桌面端 isMobile() 为 false，所有分支都不生效）：
//   桌面端：单击选中并预览、双击进入节点；手机没有 hover，双击太机械，改成：
//   单击行（有子节点）→ 进入该节点，树切到下一层，抽屉保持打开接着点；
//   单击行（叶子）→ 打开正文，抽屉保持不自动收起（M14：靠左滑抽屉或点空白遮罩手动收起）；
//   点行首箭头 → 仍是就地展开/折叠（sidebar.js 自己的 chev 手势）；
//   长按行（480ms 不位移）→ 选中高亮并弹出节点右键菜单（复用 ctxmenu）；
//   长按菜单弹出后不松手继续移动过 14px → 收起菜单、节点跟手拖拽（treedrag.arm / TOUCH_THRESHOLD）。
// 独立成文件是为了不把 mobile.js 顶过 400 行红线；由 mobile.js::init 调 init()。

const LONG_PRESS_MS = 480;
const PRESS_MOVE = 10;
let wired = false;
let press = null;
let suppressClick = false;

function isMobile() {
  return document.documentElement.dataset.host === 'mobile';
}

function drawerOpen() {
  return document.documentElement.classList.contains('mdrawer-open');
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

function nodeRowAt(target) {
  if (!target || !target.closest) return null;
  const row = target.closest('.sidebar .node');
  if (!row || row.classList.contains('att-inline-row')) return null;
  return row;
}

function nodeOfRow(row) {
  const id = Number(row && row.dataset && row.dataset.id);
  if (!id || !G.store || !G.store.nodeOf) return null;
  return G.store.nodeOf(id);
}

function cancelPress() {
  if (press && press.timer) clearTimeout(press.timer);
  press = null;
}

function startPress(target, p) {
  cancelPress();
  if (overlayOpen() || (target && target.closest && target.closest('.chev'))) return;
  const row = nodeRowAt(target);
  const node = row ? nodeOfRow(row) : null;
  if (!row || !node) return;
  const st = { row, node, sx: p.x, sy: p.y, timer: 0 };
  press = st;
  st.timer = setTimeout(() => { if (press === st) firePress(st); }, LONG_PRESS_MS);
}

function highlight(node) {
  if (G.store && G.store.setSelected) G.store.setSelected(node.id);
  const view = G.shell && G.shell.view;
  if (view && view.refreshActive) view.refreshActive();
  else if (document.querySelectorAll) {
    document.querySelectorAll('.sidebar .node').forEach((r) => {
      r.classList.toggle('active', Number(r.dataset.id) === node.id);
    });
  }
}

function openMenu(row, node, x, y) {
  const menu = G.ctxmenu;
  if (!menu || typeof menu.open !== 'function') return;
  const group = G.nodemulti && G.nodemulti.size() > 1 && G.nodemulti.has(node.id);
  let items = null;
  if (group && G.ctxmenuNodes) items = G.ctxmenuNodes.items(G.nodemulti.nodes());
  else if (G.ctxmenuNode) items = G.ctxmenuNode.items(node);
  if (!items || !items.length) return;
  const live = (document.querySelector && document.querySelector('.sidebar .node[data-id="' + node.id + '"]')) || row;
  menu.open(items, x, y, live);
}

function firePress(st) {
  press = null;
  if (G.mobile && G.mobile.cancelDrag) G.mobile.cancelDrag();   // 长按不是抽屉拖动
  suppressClick = true;                                         // 抬手没拖动时吞掉尾随 click
  const { row, node, sx, sy } = st;
  if (G.nodemulti && !(G.nodemulti.size() > 1 && G.nodemulti.has(node.id))) G.nodemulti.only(node.id);
  highlight(node);
  openMenu(row, node, sx, sy);
  // 菜单先开着待命；手指不松继续移动过阈值，treedrag 会 close 菜单并起拖；直接抬手则菜单留下
  if (G.treedrag && typeof G.treedrag.arm === 'function') G.treedrag.arm(row, node, sx, sy);
}

function enterFromTree(node) {
  const hasKids = (node.children || []).length > 0;
  const view = G.shell && G.shell.view;
  if (hasKids) {
    if (G.nodemulti) G.nodemulti.clear();
    if (view && view.navigate) view.navigate(node.id);
    return;                       // 抽屉不关：树已切到该层，接着点子节点
  }
  if (view && view.select) view.select(node);
  // M14：叶子打开正文后不自动收起抽屉，由用户左滑抽屉面或点右侧空白遮罩手动收
}

function onNodeClickCapture(event) {
  if (!isMobile() || !drawerOpen()) return;
  const target = event.target && event.target.closest ? event.target : null;
  const row = nodeRowAt(target);
  if (!row) return;
  if (suppressClick) {
    suppressClick = false;
    if (event.preventDefault) event.preventDefault();
    if (event.stopPropagation) event.stopPropagation();
    return;
  }
  if (target.closest('.chev, input, textarea, .node-rename')) return;
  const node = nodeOfRow(row);
  if (!node) return;
  if (event.preventDefault) event.preventDefault();
  if (event.stopPropagation) event.stopPropagation();
  enterFromTree(node);
}

function onTreeDblClickCapture(event) {
  if (!isMobile()) return;
  const target = event.target && event.target.closest ? event.target : null;
  if (!target || !target.closest('.sidebar')) return;
  if (event.preventDefault) event.preventDefault();
  if (event.stopPropagation) event.stopPropagation();
}

function onTouchStart(event) {
  suppressClick = false;
  if (!isMobile() || !drawerOpen()) return;
  if (!event.touches || event.touches.length !== 1) return;
  const p = touchPoint(event);
  if (p) startPress(event.target, p);
}

function onTouchMove(event) {
  if (!press) return;
  const p = touchPoint(event);
  if (!p || Math.abs(p.x - press.sx) > PRESS_MOVE || Math.abs(p.y - press.sy) > PRESS_MOVE) cancelPress();
}

function onTouchEnd() { cancelPress(); }
function onTouchCancel() { cancelPress(); }

/* 自家定时器触发了长按菜单后，系统再补一个原生 contextmenu 时别重复弹 */
function onContextMenu(event) {
  if (!isMobile() || !event.isTrusted) return;
  if (!nodeRowAt(event.target)) return;
  if (event.preventDefault) event.preventDefault();
  if (event.stopPropagation) event.stopPropagation();
}

function init() {
  if (!isMobile() || wired) return;
  wired = true;
  document.addEventListener('click', onNodeClickCapture, true);
  document.addEventListener('dblclick', onTreeDblClickCapture, true);
  document.addEventListener('contextmenu', onContextMenu, true);
  document.addEventListener('touchstart', onTouchStart, { passive: true });
  document.addEventListener('touchmove', onTouchMove, { passive: true });
  document.addEventListener('touchend', onTouchEnd, { passive: true });
  document.addEventListener('touchcancel', onTouchCancel, { passive: true });
}

G.mobileTree = { init };
})(window.Garden);