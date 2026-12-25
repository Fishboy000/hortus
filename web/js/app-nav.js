window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 跨视图跳转：图谱 / 漫游 / 附件「查看全部」共用的唯一入口，跳完把左树摆到位。
// 不导出 view 本身：跳转要连带处理「先重拉树、找不到就提示」这层兜底，
// 散在各个组件里迟早各写一份、各漏一半。

const store = G.store;
const shell = G.shell;
const { toast } = G.ui;

/* 从图谱/漫游里跳回笔记：先关图（它自己会把 #view-edit 放出来），再走正文视图的 jumpTo。
   图谱数据比前端树新（后端每次实时算），命中不到节点就先重拉一次树再试——
   否则 store 里没有这个 id 时 view.jumpTo 会静默 return，表现为"点了没反应"。
   opts.backGraph：真的从图里跳过来才亮「返回图谱」，漫游跳过来亮这个按钮是谎话。
   opts.fresh：从附件页「前往所属节点」来——人是从列表点过来的，不算从上一篇笔记跳来，
   不压返回栈、反链不标来路、右上角不亮「返回原文」（旧栈也一并清掉）。 */
async function jumpToNode(id, opts) {
  if (G.graphview && G.graphview.isOpen()) G.graphview.close();
  G.apptab.switchTab('edit');                  // 保证 #view-edit 的 display 被还原（close 里也补了一次）
  clearLevelFilter();                          // 「搜索当前层级」会把要摆出来的那一行藏掉
  if (!store.nodeOf(id)) await G.appdata.reloadTree();
  const node = store.nodeOf(id);
  if (!node) {
    toast('这篇笔记不在当前库里（可能已删除）');
    return false;                              // 调用方（漫游等）据此决定还要不要报成功
  }
  if (store.get().sideView !== 'tree') G.appside.setSideView('tree');   // 左栏停在「最近/收藏」时先把树翻出来
  const ok = await jumpNote(id, { fresh: !!(opts && opts.fresh) });     // 常规跳转：切正文（内里有未保存守卫）
  if (!ok) return false;
  // 等 jumpNote 压完栈再亮按钮：压栈要读来源那一篇的按钮状态，先改就成了谎话
  G.apptab.setBackGraphVisible(!!(opts && opts.backGraph));
  revealInTree(id);
  return true;
}

/* 当前是不是真的停在笔记 tab 的欢迎页（没有打开节点、正文区挂着欢迎页态）。 */
function isWelcomePage() {
  const open = G.editView ? G.editView.openId() : null;
  if (open !== null && open !== undefined) return false;
  const active = document.querySelector('.tb-tabs .tab.active');
  if (active && active.dataset.tab !== 'edit') return false;
  return !!(shell.dom.body && shell.dom.body.classList.contains('welcome-body'));
}

/* 当前页作为「进入预览前来源」的条目：欢迎页记 { welcome }，普通笔记记位置 / 滚动 / 图谱按钮态。
   供单击预览时暂存，等双击节点真正跳转到目标路径后才入返回栈。 */
function previewOrigin() {
  const body = shell.dom.body;
  if (isWelcomePage()) {
    return { id: null, welcome: true, scroll: body.scrollTop, editScroll: 0, backGraph: false };
  }
  const from = G.editView ? G.editView.openId() : null;
  if (from === null || from === undefined) return null;
  const ta = body ? body.querySelector('.editor') : null;   // 编辑态滚的是 textarea
  return {
    id: from,
    scroll: body ? body.scrollTop : 0,
    editScroll: ta ? ta.scrollTop : 0,
    backGraph: !!(shell.dom.backGraph && !shell.dom.backGraph.hidden),
  };
}

/* 记下离开那一刻这一篇的状态；点和当前同一篇不该产生「可返回的上一页」。
   欢迎页没有打开的节点，但仍记一条 { welcome: true } 的来路：从「最近打开」跳进对应笔记后，
   顶栏亮「返回欢迎页」；一旦又进入别的节点，这条来路作废（见 nav-history.js::arrived）。 */
function leavingEntry(toId) {
  const from = G.editView ? G.editView.openId() : null;
  if (from !== null && from !== undefined && from === toId) return null;
  return previewOrigin();
}

/* 跳转/返回共用互斥：右栏反链行很窄，快速双击会同时发出两次 jumpNote，
   两次都在 openNode 之前算来源，就会压进同一个来源两份——之后连点返回会在同一篇停两次。
   返回途中也不接新跳转，避免两次 openNode 交叉、栈和正文对不上。 */
let jumpBusy = false;
let backBusy = false;

/* 笔记间跳转的唯一入口：真的走到目标后再压栈（被未保存守卫拦下就不记）。
   正文双链、反链/出链、全局搜索、历史浏览、新建、图谱/漫游都走这里。
   opts.fresh（仅 jumpToNode 透传）：不记返回栈，成功落地后把旧栈清空——
   附件页跳来的那一次没有「原文」可回（回去浏览附件由附件页自己的现场还原负责）。
   opts.preview（侧栏最近访问单次单击）：只是高亮预览，不算真正跳转；先暂存进入预览前的
   来源页并藏起返回按钮，等双击节点跳转到目标路径时再由 navigate 转成可用的返回按钮。 */
async function jumpNote(id, opts) {
  if (jumpBusy || backBusy) return false;
  const fresh = !!(opts && opts.fresh);
  const preview = !!(opts && opts.preview);
  jumpBusy = true;
  try {
    const entry = fresh ? null : (preview ? null : leavingEntry(id));
    if (preview) G.navhistory.beginPreview(previewOrigin());
    G.navhistory.aim(entry ? entry.id : null, id);   // 反链表在这一跳的 openNode 里就要用
    await shell.view.jumpTo(id);
    if (!G.editView || G.editView.openId() !== id) {
      if (preview) G.navhistory.clear();
      return false;
    }
    if (fresh) G.navhistory.clear();                 // 不压栈也不留旧栈：不然会亮出跟这次无关的「返回原文」
    else G.navhistory.arrived(entry);
    return true;
  } finally {
    jumpBusy = false;
  }
}

/* 回上一篇：目标可能已删，先重拉树确认；跳成功才弹栈（未保存被拦下时栈保持原样）。 */
async function backNote() {
  if (backBusy || jumpBusy) return false;
  const entry = G.navhistory.top();
  if (!entry) return false;
  if (shell.dom.navBack && shell.dom.navBack.hidden) return false;   // 按钮收着就不响应
  backBusy = true;
  try {
    if (G.graphview && G.graphview.isOpen()) G.graphview.close();
    G.apptab.switchTab('edit');
    clearLevelFilter();
    if (entry.welcome) {
      // 来路是欢迎页：回欢迎页而不是找 id 为空的节点（那会被当成「上一篇已不存在」丢掉）
      await shell.view.navigate(null);
      if (!G.editView || G.editView.openId() !== null) return false;
      G.navhistory.restored(null, null);
      G.apptab.setBackGraphVisible(false);
      return true;
    }
    if (!store.nodeOf(entry.id)) await G.appdata.reloadTree();
    if (!store.nodeOf(entry.id)) {
      G.navhistory.dropTop();
      toast('上一篇已经不在了，已跳过');
      return false;
    }
    const from = G.editView ? G.editView.openId() : null;
    G.navhistory.aim(from, entry.id);
    await shell.view.jumpTo(entry.id);
    if (!G.editView || G.editView.openId() !== entry.id) return false;
    G.navhistory.restored(from, entry.id);
    G.apptab.setBackGraphVisible(!!entry.backGraph);
    if (shell.dom.body) shell.dom.body.scrollTop = entry.scroll || 0;
    const ta = shell.dom.body ? shell.dom.body.querySelector('.editor') : null;
    if (ta) ta.scrollTop = entry.editScroll || 0;
    revealInTree(entry.id);
    return true;
  } finally {
    backBusy = false;
  }
}

/* 跳过来以后把左树摆到这篇所在的层：树停父级（面包屑因此保留完整路径）、行选中并滚进可视区。
   这一层画不出这一行（孤儿 / 父级缺失 / 命中列表里没有）才退回「落到最外层祖先 + 祖先链逐层展开」——
   那时候面包屑只剩第一层，但至少看得见行；两种摆法都摆不出来就老实留原地，不硬凑。 */
function revealInTree(id) {
  const parent = store.get().parentOf.get(id);
  store.setCurrent(parent === undefined ? null : parent);
  store.setSelected(id);
  G.sidebar.resetExpanded();
  shell.view.renderCrumbs();
  G.appside.renderTree();
  if (G.sidebar.scrollToRow(shell.dom.tree, id)) return;
  const chain = G.sidebar.reveal(id);
  if (!chain.length) return;               // 连祖先都没有，树落哪儿都一样
  store.setCurrent(chain[0]);
  shell.view.renderCrumbs();
  G.appside.renderTree();
  G.sidebar.scrollToRow(shell.dom.tree, id);
}

/* 白板结果专用：归属节点是文件夹时把左树停进文件夹本身（列出子层），
   不再像普通笔记那样停在父级只看一行选中；归属是笔记时仍按常规停父级。 */
function enterNode(id) {
  const node = store.nodeOf(id);
  if (!node) return false;
  const parent = store.get().parentOf.get(id);
  store.setCurrent(node.type === 'folder' ? id : (parent === undefined ? null : parent));
  store.setSelected(id);
  G.sidebar.resetExpanded();
  shell.view.renderCrumbs();
  G.appside.renderTree();
  return true;
}

/* 「搜索当前层级」是临时过滤（只藏行不改数据）：留着它，跳过去的行会是被藏掉的那一行 */
function clearLevelFilter() {
  if (!store.get().filterQ) return;
  store.setFilter('');
  if (shell.dom.search) shell.dom.search.value = '';
}

/* 正文「查看全部」→ 附件左栏：先钉住这次的节点范围，再切视图（切过去会自动拉列表）。
   切回笔记 tab 是必须的：从图谱/浏览器里点进来时 workspace 里显示的是那两个视图。 */
function openAttachments(nodeId) {
  G.apptab.switchTab('edit');
  if (G.attachpanel && nodeId !== undefined && nodeId !== null) G.attachpanel.setScope(nodeId);
  G.appside.setSideView('attachments');
}

/* 设置 / 对账里的附件入口：不钉死范围，进视图后按当前层级现算
   —— 在根层就是全部附件，在某个子层就是那棵子树。 */
function openAttachmentLibrary() {
  G.apptab.switchTab('edit');
  if (G.attachpanel) G.attachpanel.setScope(undefined);
  G.appside.setSideView('attachments');
}

G.appnav = { jumpNote, backNote, jumpToNode, revealInTree, enterNode, clearLevelFilter, openAttachments, openAttachmentLibrary, isWelcomePage, previewOrigin };
})(window.Garden);
