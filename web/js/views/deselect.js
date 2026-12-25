window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 点空白处取消选择：认**左树的行外区域**与**附件栏的行外区域**。
// 左树空白处左键双击还兼作「新建」（弹新建选择窗：列表 / 白板），
// 与 Ctrl+N 同一个入口。
//
// 范围就这两块——正文区不参与：那边点哪儿都可能是在选词、放光标、点链接或图片，
// 一旦把「点正文」也当成取消，误触的代价是把正在看的东西换掉，收益却很小。
//
// 判定看 DOM 归属而不看坐标——滚动、缩放、树长短变化都会让坐标判定差几像素，
// 而「这个点落在哪个元素里」是确定的。双击复用同一份判定，保证单击取消与双击
// 新建认的是同一块空白，不会一个说空白、另一个说不是。
//
// 拖拽松手也会产生一次 click，所以拖拽进行中一律不理；收摊后那一次 click / dblclick
// 由 treedrag / attachdrag 自己的 swallowClick 在捕获阶段吞掉。

// 本文件的 script 标签排在 app-shell.js 之前，模块顶部拿不到 G.shell，
// 一律在函数里取（调用发生在 bootstrap 之后，那时 shell 早已建好）。

function dragging() {
  return !!((G.treedrag && G.treedrag.isDragging())
    || (G.attachdrag && G.attachdrag.isDragging()));
}

function isLeft(event) {
  return !event || event.button === 0 || event.button === undefined;
}

/* 左树里除了节点行，还有附件组 / 引用组这两块内容：组头、「显示全部」按钮、
   行与行之间的缝、更多行。它们都不算空白——双击组头或落在行缝上就弹新建窗，
   用起来正是「双击附件却被新建节点拦下」。 */
const CONTENT = '.node, .att-group, .ref-group, .list-empty';

/* 左树：落在 #tree 内、但不在任何内容块上 = 空白。 */
function isTreeBlank(event) {
  if (!isLeft(event) || dragging()) return false;
  const target = event.target;
  return !!(target && target.closest && !target.closest(CONTENT));
}

function onTreeClick(event) {
  if (isTreeBlank(event)) cancel();
}

function onTreeDblClick(event) {
  if (!isTreeBlank(event)) return;
  if (G.whiteboard && G.whiteboard.chooser) G.whiteboard.chooser();
  else if (G.appnode) G.appnode.createNode();
}

async function cancel() {
  if (G.attmulti) G.attmulti.clear();      // 附件选中集是独立一套，点空白也一起收掉
  const done = await G.shell.view.clearSelection();
  if (!done) return;                       // 正文没保存上 / 本来就没选节点：clearSelection 已处理
  if (G.hovercard) G.hovercard.hide();
  G.appside.refreshStar();                 // 没有选中项，☆ 要跟着收起来
}

/* 附件栏：落在行外（空白、分组缝、失败卡、仅列出前 N 个那行）就取消附件选择。
   只清附件的选中集，不碰节点选择——取消节点会换掉正文，这里点空白没那个意思。
   附件行本身不在这里处理：它的 click 是「选中 / 再点一次打开」。 */
function onListClick(event) {
  if (!isLeft(event) || dragging()) return;
  const target = event.target;
  if (!target || !target.closest) return;
  if (target.closest('.att-row')) return;
  if (G.attmulti) G.attmulti.clear();
}

function bind() {
  const tree = G.shell.dom.tree;
  if (tree) {
    tree.addEventListener('click', onTreeClick);
    tree.addEventListener('dblclick', onTreeDblClick);
  }
  const list = document.getElementById('attachList');
  if (list) list.addEventListener('click', onListClick);
}

G.deselect = { bind, cancel };
})(window.Garden);
