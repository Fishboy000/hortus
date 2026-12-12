window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 外部拖放「光标现在压着哪里」：树节点行 / 面包屑 / 附件面板。
//
// 先问引擎自己：event.target 是浏览器做完 hit-test 之后认定的「光标压着谁」，
// 由合成层按真实屏幕坐标算出，**不经过 clientX/clientY 这一道转手**。外部拖放时
// 壳把 clientX/clientY 填歪（WebView2 会填成拖放图像的左上角，缩略图多大偏多少，
// 所以看着像「偏移不恒定」），target 仍然是准的。
//
// 只有 target 是 body / html 这种粗粒度结果（说明这一步没有逐元素 hit-test）时，
// 才退回按坐标算——那是 attachdrop 里 coordOf 的事。

const store = G.store;

function rowAt(x, y) {
  const treeEl = document.getElementById('tree');
  if (!treeEl || !G.treedrop || !G.treedrop.rowAtY) return null;
  const box = treeEl.getBoundingClientRect();
  if (x < box.left || x > box.right || y < box.top || y > box.bottom) return null;
  const row = G.treedrop.rowAtY(treeEl, y);
  if (!row) return null;
  const id = Number(row.dataset.id);
  if (!id) return null;
  return { id, name: row.dataset.name || '该节点', el: row, kind: 'row' };
}

function crumbAt(x, y) {
  const box = document.getElementById('crumbs');
  if (!box) return null;
  const outer = box.getBoundingClientRect();
  if (x < outer.left || x > outer.right || y < outer.top || y > outer.bottom) return null;
  for (const crumb of box.querySelectorAll('.crumb')) {
    const rect = crumb.getBoundingClientRect();
    if (y < rect.top || y > rect.bottom || x < rect.left || x > rect.right) continue;
    const id = Number(crumb.dataset.id);
    if (!id) return null;                         // 家图标没有 id，根目录挂不了附件
    return { id, name: crumb.textContent.trim() || '上一层', el: crumb, kind: 'crumb' };
  }
  return null;
}

function panelAt(x, y) {
  const panel = document.getElementById('sideAttach');
  if (!panel || panel.hidden) return null;
  const rect = panel.getBoundingClientRect();
  if (x < rect.left || x > rect.right || y < rect.top || y > rect.bottom) return null;
  return ownerOf(panel, 'panel');
}

// 树里当前层的附件组：整组都归它自带的 data-node（组头、某条附件、组内的缝）
function groupAt(x, y) {
  const treeEl = document.getElementById('tree');
  if (!treeEl) return null;
  const box = treeEl.getBoundingClientRect();
  if (x < box.left || x > box.right || y < box.top || y > box.bottom) return null;
  for (const group of treeEl.querySelectorAll('.att-group')) {
    const rect = group.getBoundingClientRect();
    if (y < rect.top || y > rect.bottom || x < rect.left || x > rect.right) continue;
    const id = Number(group.dataset.node);
    if (!id) continue;
    return { id, name: nameOf(id, '当前层'), el: group, kind: 'group' };
  }
  return null;
}

// 树里除行以外的地面（空白、占位卡片）→ 当前所在的这一层
function layerAt(x, y) {
  const treeEl = document.getElementById('tree');
  if (!treeEl) return null;
  const box = treeEl.getBoundingClientRect();
  if (x < box.left || x > box.right || y < box.top || y > box.bottom) return null;
  const state = store.get();
  if (state.activeTags && state.activeTags.length) return null;   // 筛选态是跨层结果
  return layerOf(treeEl);
}

function bodyAt(x, y) {
  const main = document.querySelector('main.content');
  if (!main) return null;
  const box = main.getBoundingClientRect();
  if (x < box.left || x > box.right || y < box.top || y > box.bottom) return null;
  return noteOf(main);
}

// 「最近访问 / 收藏」列表里的行：用户眼里那就是一篇一篇的笔记，拖上去就该归它
function sideRowAt(x, y) {
  for (const id of ['recentList', 'favList']) {
    const list = document.getElementById(id);
    if (!list) continue;
    const box = list.getBoundingClientRect();
    if (x < box.left || x > box.right || y < box.top || y > box.bottom) continue;
    for (const row of list.querySelectorAll('.side-row[data-id]')) {
      const rect = row.getBoundingClientRect();
      if (y < rect.top || y > rect.bottom || x < rect.left || x > rect.right) continue;
      const nid = Number(row.dataset.id);
      if (nid) return { id: nid, name: nameOf(nid, '该笔记'), el: row, kind: 'side' };
    }
  }
  return null;
}

function hitAt(x, y) {
  return rowAt(x, y) || sideRowAt(x, y) || groupAt(x, y) || crumbAt(x, y)
    || panelAt(x, y) || layerAt(x, y) || bodyAt(x, y);
}

/* fromTarget 返回三态，调用方靠这个区分「确定没有落点」和「这一层判不出来」——
   两者混成一个 null 就会又退回去猜坐标。
     · 落点对象 → 光标确实压在一个可放置的地方
     · null      → 光标压在具体元素上，但不在任何落点里（工具栏、右侧面板、面包屑的缝）
     · undefined → target 太粗（body/html），判不出精度，交给坐标 */
const ZONE_SEL = ['#crumbs', '#sideAttach'];

function inZone(node) {
  for (const sel of ZONE_SEL) if (node.closest(sel)) return true;
  return false;
}

function nameOf(id, fallback) {
  const node = store.nodeOf(id);
  return (node && node.name) || fallback;
}

/* 附件总览是个「列表」，归谁要看这块列表在看谁，不是看选中项——列表可能停在
   全库（getViewNodeId 为 null），那时根本没有归属可言；按选中项归会把文件塞进
   用户没在看的节点，拖完只会觉得「不知道放哪去了」。
   getViewNodeId 返回 undefined 说明还没渲染过，这时才退回选中项。 */
function panelOwner() {
  if (G.attachpanel && G.attachpanel.getViewNodeId) {
    const scoped = G.attachpanel.getViewNodeId();
    if (scoped !== undefined) return scoped;
  }
  return store.get().selectedId;
}

function ownerOf(el, fallback) {
  const id = panelOwner();
  if (id === null || id === undefined) return null;
  return { id, name: nameOf(id, fallback), el, kind: 'panel' };
}

function layerOf(el) {
  const id = store.get().currentId;
  if (id === null || id === undefined) return null;
  return { id, name: nameOf(id, '当前层'), el, kind: 'layer' };
}

function noteOf(el) {
  const id = store.get().selectedId;
  if (id === null || id === undefined) return null;
  return { id, name: nameOf(id, '当前笔记'), el, kind: 'body' };
}

/* 六段判定各自返回三态，fromTarget 只负责按顺序问、谁先给答案就听谁的：
     · 落点对象 → 命中
     · null      → 认这块地方，但不接受放置（落空）
     · undefined → 不是我这块，问下一个                                          */

function rowHit(node) {
  const row = node.closest('#tree .node[data-id]');
  if (!row) return undefined;
  const id = Number(row.dataset.id);
  if (!id) return undefined;
  return { id, name: row.dataset.name || '该节点', el: row, kind: 'row' };
}

/* 树里的附件组自带归属节点（`attachinline` 写在 data-node 上）——它就是「这一层」
   的附件区。拖到组头、某一条附件、或行与行之间的缝，语义都是「加到这一层」，
   所以整组都算落点，折叠与否都一样；组上那一格是权威，不靠 currentId 去猜。 */
function groupHit(node) {
  const group = node.closest('#tree .att-group');
  if (!group) return undefined;
  const id = Number(group.dataset.node);
  if (!id) return undefined;
  return { id, name: nameOf(id, '当前层'), el: group, kind: 'group' };
}

/* 「最近访问 / 收藏」列表里的行：用户眼里那是一篇一篇的笔记，拖上去就该归它。
   这两个列表是跨层的，行本身带着 node id，所以也不用猜「这一层」是谁。 */
function sideRowHit(node) {
  const row = node.closest('#recentList .side-row[data-id], #favList .side-row[data-id]');
  if (!row) return undefined;
  const id = Number(row.dataset.id);
  if (!id) return undefined;
  return { id, name: nameOf(id, '该笔记'), el: row, kind: 'side' };
}

function crumbHit(node) {
  const crumb = node.closest('#crumbs .crumb');
  if (!crumb) return undefined;
  const id = Number(crumb.dataset.id);
  if (!id) return null;                          // 家图标没有 id，根目录挂不了附件
  return { id, name: crumb.textContent.trim() || '上一层', el: crumb, kind: 'crumb' };
}

function panelHit(node) {
  const panel = node.closest('#sideAttach');
  if (!panel || panel.hidden) return undefined;  // 面板没显示就当它不存在
  return ownerOf(panel, '选中节点');
}

/* 树里的空白与占位卡片（「此文件夹为空」）属于当前所在的这一层——文件管理器里
   那片空白就是这一层的地面，不该判成落空。标签筛选时树里是跨层结果，没有
   「这一层」可言，照旧算落空。根目录 currentId 为 null：附件必须挂在节点上。 */
function treeHit(node) {
  const tree = node.closest('#tree');
  if (!tree) return undefined;
  const state = store.get();
  if (state.activeTags && state.activeTags.length) return null;
  return layerOf(tree);
}

/* 正文整块：拖到正在读的这篇上，就归这篇。正文渲染跟的就是 selectedId，
   两者不会分叉；欢迎页没有归属，明确落空。 */
function bodyHit(node) {
  const main = node.closest('main.content');
  if (!main) return undefined;
  return noteOf(main);
}

// 顺序即优先级：越具体的越靠前，树空白放在附件组之后，组内的缝才不会被它抢走
const HITS = [rowHit, sideRowHit, groupHit, crumbHit, panelHit, treeHit, bodyHit];

function fromTarget(event) {
  const node = event && event.target;
  if (!node || node.nodeType !== 1 || !node.closest) return undefined;
  for (const hit of HITS) {
    const dest = hit(node);
    if (dest !== undefined) return dest;
  }
  if (inZone(node)) return null;      // 落点区域里但不在可放置的东西上 → 明确落空
  // body / html 说明这一步没有逐元素 hit-test，判不出精度，退回坐标
  if (node === document.body || node === document.documentElement) return undefined;
  // 具体的正文元素：光标确实不在落点上
  return null;
}

/* 落空时该说什么：根目录不是合法归属（附件必须挂在节点上），说「拖到节点上」
   会让人以为是自己拖偏了，反复试。全库附件视图更别扭——眼前这块就是附件区，
   再让用户「拖到附件区」等于什么都没说。 */
function noDropTip() {
  const state = store.get();
  if (state.sideView === 'attachments' && G.attachpanel && G.attachpanel.getViewNodeId
      && G.attachpanel.getViewNodeId() === null) {
    return '这里是全库附件视图，先打开一篇笔记或进入一个层级再拖';
  }
  const id = state.currentId;
  if (id === null || id === undefined) return '根目录挂不了附件，先进入一个节点';
  return '拖到节点行、附件区或正文上再松手';
}

G.draghit = { hitAt, fromTarget, noDropTip };
})(window.Garden);
