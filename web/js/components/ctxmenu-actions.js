window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 右键菜单的动作层：一律走既有 api 封装，改完统一刷树 / 星标 / 标签计数。
// app.js 启动时 bind({ view, treeEl, renderTree, reloadTree, refreshStar, renderFavView, loadTags, applyTags })。
// 这里不自己拿 DOM 之外的东西，也就不需要知道面板怎么摆。

const { api } = G.api;
const store = G.store;
const { toast } = G.ui;

let ui = {};

function bind(refs) {
  ui = refs || {};
}

function currentFolder() {
  return store.get().currentId;
}

function openNode(node) {
  // 不分类型：打开就是选中并在正文区显示（能不能装子项跟"打开"没关系）
  ui.view.select(node);
}

/* ---------------- 新建 / 重命名 ---------------- */
/* 一律建 folder；建完进父级、自动进标题编辑（与左下角「新建」同一套行为） */
async function createIn(parentId) {
  const node = await api.create('未命名', parentId, 'folder').catch(() => null);
  if (!node) return;
  await ui.reloadTree();
  ui.view.navigate(parentId);
  startRename(node);
  toast('已新建，先起个名字');
}

async function createSibling(node) {
  const parent = store.get().parentOf.get(node.id);
  return createIn(parent === undefined ? null : parent);
}

function startRename(node) {
  return G.sidebar.beginRename(ui.treeEl, node.id, {
    onDone: (next) => commitRename(node.id, next),
  });
}

async function renameNode(node) {
  if (startRename(node)) return;
  await ui.view.jumpTo(node.id);                       // 行不在当前层：先跳过去再改名
  if (!startRename(node)) toast('这一行不在树视图里，可在标题上双击改名');
}

async function commitRename(id, next) {
  if (next) {
    const res = await api.rename(id, next).catch(() => null);
    if (!res) {
      ui.renderTree();
      return;
    }
    await ui.reloadTree();
    if (store.get().selectedId === id) ui.view.rebuild();
    toast('已重命名');
  }
  ui.renderTree();
}

/* ---------------- 收藏 / 标签 / 移动 ---------------- */
async function toggleStar(node) {
  const next = !node.is_starred;
  const res = await api.star(node.id, next).catch(() => null);
  if (!res) return;
  // 星标 = 置顶：顺序由后端 sort_key 决定，必须重拉树，否则只是本地标记变了、位置不动
  await ui.reloadTree();
  ui.renderTree();
  ui.refreshStar();
  if (store.get().sideView === 'fav') ui.renderFavView();
  toast(next ? '已加入收藏' : '已取消收藏');
}

function editTags(node) {
  G.ctxmenuTags.open(node, {
    onSaved: async (tags) => {
      node.tags = tags;
      store.notify();
      // 标签编辑不会重拉树，图谱里的标签/节点数据同样要标脏
      if (G.graphview) G.graphview.invalidate();
      await ui.loadTags();                             // 标签计数会变，重拉一次
      if (store.get().activeTags.length) ui.applyTags(store.get().activeTags);
      ui.renderTree();
    },
  });
}

function moveNode(node) {
  G.ctxmenuMove.open(node, {
    onMoved: async (targetId) => {
      const wasCurrent = store.get().currentId === node.id;
      await ui.reloadTree();
      if (wasCurrent) ui.view.navigate(targetId);
      ui.renderTree();
      ui.view.renderCrumbs();
    },
  });
}

/* ---------------- 复制 / 反链 ---------------- */
async function copy(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      toast(`已复制：${text}`);
      return;
    }
  } catch (err) {
    /* 权限被拒就走下面的兜底 */
  }
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand('copy');
    toast(`已复制：${text}`);
  } catch (err) {
    toast('复制失败，请手动选取');
  }
  ta.remove();
}

function copyRef(node) {
  return copy(`[[${node.name}]]`);
}

/* 把当前节点作为「引用」挂到另一个节点名下：目标选择器复用「移动到…」那一套
   （refpicker 里），选完 ref_add(source=本节点, target=目标)。 */
function addNodeRef(node) {
  if (!G.refpicker || !G.refpicker.openNodeRef) return;
  G.refpicker.openNodeRef(node);
}

function copyPath(node) {
  return copy(store.pathNames(node.id).join(' / '));
}

/* 右键导出：节点写 md、附件复制原件；目录直接弹系统选择器，不弹配置框。 */
function exportNode(node) {
  if (G.ctxmenuExport) return G.ctxmenuExport.openNode(node);
  return toast('导出组件还没加载');
}

function exportNodes(nodes) {
  if (G.ctxmenuExport) return G.ctxmenuExport.openNodes(nodes);
  return toast('导出组件还没加载');
}

async function showBacklinks(node) {
  await ui.view.select(node);                          // 反链是「当前节点」的，先打开它
  const panel = document.getElementById('rightPanel');
  if (panel && panel.classList.contains('collapsed')) G.rightpanel.togglePanel();
  const section = document.getElementById('blSection');
  if (section && section.classList.contains('closed')) G.rightpanel.toggleSection('backlinks');
}

/* 节点内容历史：树节点右键的直接入口，与编辑器内右键 / 全部历史浏览共用面板 */
function showHistory(node) {
  if (!G.historyPanel) return toast('历史面板还没加载');
  return G.historyPanel.open({ nodeId: node.id });
}

/* ---------------- 回收站 / 空白区 ---------------- */
async function trashNode(node) {
  const wasCurrent = store.get().currentId === node.id;
  const parent = store.get().parentOf.get(node.id);
  const res = await api.remove(node.id).catch(() => null);
  if (!res) return;
  await ui.reloadTree();
  if (wasCurrent) ui.view.navigate(parent === undefined ? null : parent);
  ui.renderTree();
  toast('已放入回收站（侧栏底部可恢复）');
}

function expandAll() {
  G.sidebar.expandAll();
  ui.renderTree();
}

function collapseAll() {
  G.sidebar.collapseAll();
  ui.renderTree();
}

async function refreshTree() {
  await ui.reloadTree();
  ui.renderTree();
  toast('已刷新');
}

/* ---------------- 加密 ---------------- */
function toggleEncryption(node) {
  if (!G.encryption) return toast('加密功能还没加载');
  return G.encryption.toggleNode(node);
}

function lockEncryption() {
  if (!G.encryption) return toast('加密功能还没加载');
  return G.encryption.lockNow();
}

function changeEncryptionPassword() {
  if (!G.encryption) return toast('加密功能还没加载');
  return G.encryption.promptChange();
}

/* ---------------- 多选批量（ctxmenu-nodes.js 调这些） ---------------- */
/* 移动一组：目标选择器与单个共用，禁选取整组子树的并集 */
function moveNodes(nodes) {
  const ids = (nodes || []).map((node) => node.id);
  const wasCurrent = ids.includes(store.get().currentId);
  G.ctxmenuMove.openNodes(nodes, {
    onMoved: (targetId) => {
      if (wasCurrent) ui.view.navigate(targetId);
      ui.view.renderCrumbs();
    },
  });
}

async function starNodes(nodes, starred) {
  const ids = (nodes || []).map((node) => node.id);
  const res = await api.starMany(ids, starred).catch(() => null);
  if (!res) return;
  await ui.reloadTree();                       // 星标 = 置顶，顺序得重排
  ui.renderTree();
  ui.refreshStar();
  if (store.get().sideView === 'fav') ui.renderFavView();
  toast(starred ? `已收藏 ${ids.length} 项` : `已取消收藏 ${ids.length} 项`);
}

/* 多于 1 项先弹一次轻确认：回收站能恢复，但误点带走 5 个也够烦的 */
function trashNodes(nodes) {
  const ids = (nodes || []).map((node) => node.id);
  if (!ids.length) return;
  if (ids.length === 1) return submitTrash(ids);
  G.ctxmenuDialog.open({
    title: `将 ${ids.length} 项放入回收站？`,
    hint: '可从回收站恢复',
    okText: '放入回收站',
    onOk: (close) => {
      close();
      submitTrash(ids);
    },
  });
}

async function submitTrash(ids) {
  const cur = store.get().currentId;
  const wasCurrent = ids.includes(cur);
  const parent = wasCurrent ? store.get().parentOf.get(cur) : undefined;
  const res = await api.removeMany(ids).catch(() => null);
  if (!res) return;
  await ui.reloadTree();
  if (wasCurrent) ui.view.navigate(parent === undefined ? null : parent);
  if (G.nodemulti) G.nodemulti.clear();
  ui.renderTree();
  toast(`已把 ${ids.length} 项放入回收站`);
}

/* 多条路径 / 引用名换行拼接：一次复制，粘到哪儿都是一份清单 */
function copyPaths(nodes) {
  const lines = (nodes || []).map((node) => store.pathNames(node.id).join(' / '));
  return copy(lines.join('\n'));
}

function copyNodeRefs(nodes) {
  return copy((nodes || []).map((node) => `[[${node.name}]]`).join('\n'));
}

G.ctxActions = {
  bind, currentFolder, openNode, createIn, createSibling, renameNode, toggleStar, editTags, moveNode,
  copy, copyRef, addNodeRef, copyPath, exportNode, exportNodes, showBacklinks, showHistory, trashNode,
  expandAll, collapseAll, refreshTree,
  toggleEncryption, lockEncryption, changeEncryptionPassword,
  moveNodes, starNodes, trashNodes, copyPaths, copyNodeRefs,
};
})(window.Garden);
