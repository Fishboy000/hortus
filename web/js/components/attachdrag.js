window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件行拖拽：把附件拖到某个节点行上 = 改归属。
// 附件没有层级也没有序号，所以不分三区、不画插入线——指针落在哪一行，就归到哪个节点。
// 落点只有两处：同屏的节点行（子节点）与面包屑（各级祖先）；空白、附件行、容器外一律 no-drop。
// 面包屑的最后一格（当前层）也接：正文附件区里既有本层的卡片、也有归属在更深一层的，
// 后者拖上来正好是「升到本层」。本来就归当前层的仍然不放，提示「已在这一层」。
// 视觉沿用 treedrag.css 的 .td-src / .td-ghost / .td-into / body.td-dragging；
// 命中判定复用 treedrop.rowAtY，与节点拖拽同一套「排掉附件行与隐藏行」的口径。

const { api } = G.api;
const { el, toast } = G.ui;

const THRESHOLD = 5;       // 位移阈值：不越过它仍按点击处理（附件行点击 = 打开文件）
const EDGE = 24;           // 指针进入容器上下 24px 内开始自动滚动
const STEP = 16;           // 每帧滚动像素

let drag = null;

/* ---------------- 挂载 ---------------- */
/* owner = 这一行挂在哪一层（树内附件组 / 正文卡片）。引用条目改挂时要知道从哪儿摘，
   否则后端只能靠记录里的主归属猜，老数据（node_id 为空）会摘错或摘不掉。 */
function attach(row, item, owner) {
  if (!item || !item.id) return;
  if (item.exists === false) return;      // 离线的附件没有可搬的文件，拖了只会报错
  // 手机端树状栏里不挂 5px 即刻起拖：看列表滑动时太容易误拖；正文附件卡片保持原行为
  const mobile = G.mobile && G.mobile.isMobile && G.mobile.isMobile();
  const inSidebar = row.closest && row.closest('.sidebar');
  if (!(mobile && inSidebar)) row.addEventListener('pointerdown', (event) => onDown(event, row, item, owner));
  // 行里的 <img> 默认是原生可拖的：一旦浏览器接手 dragstart，pointermove 就断流，
  // 幽灵行会卡在半路。整行拦掉，拖拽只走我们自己这套
  row.addEventListener('dragstart', (event) => event.preventDefault());
}

function isDragging() {
  return !!(drag && drag.active);
}

function onDown(event, row, item, owner) {
  if (event.button !== 0) return;                     // 只认左键
  // 上一局还没收（触控第二根手指、或上次在窗口外松手丢了 pointerup）：
  // 直接覆盖 `drag` 会把旧的 .td-layer 和 tick 链留成孤儿——两层幽灵叠着、
  // 两条 tick 各滚一次、源卡片永远淡着。先把旧的收干净再开新局，顺带自愈卡住的会话。
  if (drag) endDrag();
  bindWindow();
  drag = {
    item, row, owner, sx: event.clientX, sy: event.clientY,
    x: event.clientX, y: event.clientY,
    active: false, target: null, layer: null, ghost: null, hint: null,
    intoEl: null, raf: 0,
  };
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
    if (Math.abs(drag.x - drag.sx) <= THRESHOLD && Math.abs(drag.y - drag.sy) <= THRESHOLD) return;
    startDrag();
  }
  event.preventDefault();                              // 拖动中不许选字
  if (G.breadcrumbs) G.breadcrumbs.hover(drag.x, drag.y);   // 压到 … 就展开祖先，面板行也算落点
  paint(targetAt(drag.x, drag.y));
  place();
}

function startDrag() {
  drag.active = true;
  G.ctxmenu.close();
  document.body.classList.add('td-dragging');
  drag.row.classList.add('td-src');
  drag.layer = el('div', 'td-layer');
  drag.ghost = ghostOf(drag.row);
  drag.hint = el('div', 'td-hint');
  drag.layer.append(drag.ghost, drag.hint);
  document.body.appendChild(drag.layer);
  document.addEventListener('keydown', onKey, true);
  drag.raf = requestAnimationFrame(tick);
}

/* 幽灵行：克隆一份 DOM 跟着指针走（cloneNode 不带事件监听，安全） */
function ghostOf(row) {
  const ghost = row.cloneNode(true);
  ghost.classList.add('td-ghost');
  ghost.classList.remove('active', 'td-src');
  ghost.style.width = `${row.getBoundingClientRect().width}px`;
  return ghost;
}

/* 边缘自动滚动：树是 overflow-y:auto，滚动后落点必须重算。
   指针停在树外（多半是拖到了面包屑上）就不滚——否则会一路滚到底还停不下来 */
function tick() {
  if (!drag || !drag.active) return;
  const treeEl = treeOf();
  if (treeEl) {
    const rect = treeEl.getBoundingClientRect();
    const inTree = drag.y >= rect.top && drag.y <= rect.bottom;
    let dy = 0;
    if (inTree && drag.y < rect.top + EDGE) dy = -STEP;
    else if (inTree && drag.y > rect.bottom - EDGE) dy = STEP;
    if (dy) {
      treeEl.scrollTop += dy;
      paint(targetAt(drag.x, drag.y));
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

/* ---------------- 命中的是谁 ---------------- */
function treeOf() {
  return document.getElementById('tree');
}

/* { id, name, row|el } | null —— 只有节点行与面包屑算落点；已经归在它名下的也不用动 */
function targetAt(x, y) {
  return crumbAt(x, y) || rowAt(x, y);
}

/* 面包屑：拖到路径上的某一级 = 归到那个节点。
   它是「上一层」唯一的出口——附件组只画当前层，树里没有父节点的行。
   家图标（根）不接：附件必须挂在某个节点上。
   当前层得看这一张的归属：本来就归这儿的不能放（原地一圈没意义），
   但归属在别处（多半在更深一层）的卡片拖上来，正好是「升到本层」，必须接。
   判据只能是 item.node_id，不能是「这一格是不是 current」——正文附件区里
   本层与别层的卡片混在一排，长得一模一样，只有归属能区分。 */
function crumbAt(x, y) {
  if (!G.breadcrumbs || !G.breadcrumbs.targetAt) return null;
  const hit = G.breadcrumbs.targetAt(x, y);
  if (!hit || !hit.id) return null;                          // 家图标没有 id，根目录挂不了附件
  return { id: hit.id, name: hit.name || '上一层', el: hit.el,
           same: hit.id === drag.item.node_id };             // 已经归这儿：不放，只解释原因
}

function rowAt(x, y) {
  const treeEl = treeOf();
  if (!treeEl) return null;
  const box = treeEl.getBoundingClientRect();
  if (x < box.left || x > box.right || y < box.top || y > box.bottom) return null;
  const row = G.treedrop.rowAtY(treeEl, y);
  if (!row) return null;                               // 空白 / 附件行：都不接
  const id = Number(row.dataset.id);
  if (!id || id === drag.item.node_id) return null;
  return { id, name: row.dataset.name || '目标', row };
}

function paint(target) {
  clearPaint();
  if (!drag) return;
  if (target && target.same) {                         // 落在自己当前归属上：不放，但别让人以为拖歪了
    drag.target = null;
    document.body.classList.add('td-no-drop');
    drag.hint.textContent = '已在这一层';
    return;
  }
  drag.target = target;
  if (!target) {
    document.body.classList.add('td-no-drop');
    return;
  }
  const box = target.el || target.row;                 // 节点行与面包屑各自高亮自己的元素
  box.classList.add('td-into');
  drag.intoEl = box;
  // 引用拖过去只是改挂，别说成「归到」（那会让人以为文件搬走了）
  drag.hint.textContent = drag.item.is_ref
    ? `引用改挂到「${target.name}」`
    : `附件归到「${target.name}」`;
}

function clearPaint() {
  if (!drag) return;
  if (drag.intoEl) drag.intoEl.classList.remove('td-into');
  drag.intoEl = null;
  if (drag.hint) drag.hint.textContent = '';
  document.body.classList.remove('td-no-drop');
}

/* ---------------- 收尾 ---------------- */
function onUp() {
  if (!drag) return;
  const active = drag.active;
  const target = drag.target;
  const item = drag.item;
  const owner = drag.owner;
  const name = target ? target.name : '';
  endDrag();
  if (!active) return;                                 // 没越过阈值：这是点击，原样交给 click
  swallowClick();                                      // 附件行的 click 是「打开文件」，必须吞掉
  if (!target) return;
  commit(item, target.id, name, owner);
}

/* 原件 = 真搬文件、改主归属；引用 = 只把这条引用改挂过去（文件与主归属都不动）。
   混着做的话，从引用行拖一下就把别人的原件搬走了，原节点还会少一张。 */
function commit(item, nodeId, name, fromNodeId) {
  if (item.is_ref) return rehang(item, nodeId, name, fromNodeId);
  return api.attachmentsMove(item.id, nodeId, 'relocate', fromNodeId)
    .then(async (res) => {
      if (!res) return;                                // 失败已由 api 层 toast
      // 树结构没变（只换了归属）：刷徽标 + 重画附件组 + 附件总览
      await G.appdata.refreshAttachmentCounts();
      if (G.attachview && G.attachview.reload) G.attachview.reload();   // 正文那块也得少一张
      const message = `已把「${item.name || '附件'}」移到「${name}」`;
      if (G.moveundo) G.moveundo.notify(message);
      else toast(message);
    })
    .catch(() => {});   // 撞名被拒（目标已有同名附件）：api 层已 toast，这里只吞 rejection
}

async function rehang(item, nodeId, name, fromNodeId) {
  if (fromNodeId === undefined || fromNodeId === null) {
    return toast('看不出这一行挂在哪一层，先在树里选中那个节点再拖');
  }
  if (!G.refpicker || !G.refpicker.rehangTo) return;
  const res = await G.refpicker.rehangTo(item, fromNodeId, nodeId);
  if (!res) return;
  await G.appdata.refreshAttachmentCounts();
  if (G.attachview && G.attachview.reload) G.attachview.reload();
  const message = `已把这条引用改挂到「${name}」`;
  if (G.moveundo) G.moveundo.notify(message);
  else toast(message);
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
  event.stopPropagation();                             // 别让 app-keys 的「返回上一级」跟着执行
  onCancel();
}

/* 拖动收摊后紧跟着的那一次 click/dblclick 要吞掉（否则顺带打开文件） */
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
  unbindWindow();
  if (drag) {
    drag.row.classList.remove('td-src');
    if (drag.layer) drag.layer.remove();
    window.cancelAnimationFrame(drag.raf);
  }
  document.body.classList.remove('td-dragging');
  document.body.classList.remove('td-no-drop');
  if (G.breadcrumbs) G.breadcrumbs.close();
  drag = null;
}

function abort() {
  if (drag) onCancel();
}

G.attachdrag = { attach, isDragging, abort };
})(window.Garden);
