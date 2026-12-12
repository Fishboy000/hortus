window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 当前节点的写操作：新建、删除、标题就地编辑。
// 树上同名动作在 components/ctxmenu-actions.js，这里只管内容区那一路。

const { api } = G.api;
const store = G.store;
const shell = G.shell;
const { toast } = G.ui;

/* ---------------- 新建 ---------------- */
/* 不分类型（2026-10-28 拍板）：一律建 folder，建完直接进标题编辑 + 正文编辑态。
   v1 的 DEFAULT_NODE_TYPE 也是 folder，与老软件一致。 */
async function createNode() {
  const folderId = store.get().currentId;
  let node = null;
  try {
    node = await api.create('未命名', folderId, 'folder');
  } catch (err) {
    return;
  }
  if (!node) return;
  await G.appdata.reloadTree();
  await G.appnav.jumpNote(node.id);
  G.shell.setMode('edit');
  beginTitleEdit();
  toast('已新建，先起个名字');
}

/* 多选就整组，否则主选中那一个。附件行不参与多选，所以这里只看选择集与 selectedId */
function targetIds() {
  if (G.nodemulti && G.nodemulti.size() > 1) return G.nodemulti.list();
  const id = store.get().selectedId;
  return id ? [id] : [];
}

/* 二次确认闸门：认「这一组」，不认时间戳。只记时间戳的话，按一次 Delete 后换选中
   再按一次，会把刚选上的那个直接删掉（2026-10-31 边界实测复现）；多选同理，
   换一组选中就必须重新确认，不能沿用上一组的「已按过一次」。 */
function armed(key) {
  const pending = shell.pendingDelete;
  if (pending && pending.key === key) return true;
  shell.pendingDelete = { key, at: Date.now() };
  const many = key.includes(',');
  toast(many ? `再按一次 Delete 确认删除这 ${key.split(',').length} 项` : '再按一次 Delete 确认删除');
  setTimeout(() => {
    const now = shell.pendingDelete;
    if (now && now.key === key) shell.pendingDelete = null;
  }, 3000);
  return false;
}

async function deleteSelected() {
  const ids = targetIds();
  if (!ids.length) return toast('先选中一个节点');
  const key = ids.slice().sort((a, b) => a - b).join(',');
  if (!armed(key)) return;
  shell.pendingDelete = null;

  const cur = store.get().currentId;
  const wasCurrent = ids.includes(cur);
  const parent = wasCurrent ? store.get().parentOf.get(cur) : store.get().parentOf.get(ids[0]);
  const res = ids.length > 1
    ? await api.removeMany(ids).catch(() => null)
    : await api.remove(ids[0]).catch(() => null);
  if (!res) return;
  if (G.nodemulti) G.nodemulti.clear();
  toast(`已删除（含 ${(res.removed || []).length} 项）`);
  await G.appdata.reloadTree();
  if (ids.length === 1 || wasCurrent) shell.view.navigate(parent === undefined ? null : parent);
}

function beginTitleEdit() {
  const title = shell.dom.title;
  const id = store.get().selectedId;
  if (!id) return;
  title.setAttribute('contenteditable', 'true');
  title.focus();
  const range = document.createRange();
  range.selectNodeContents(title);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
}

async function commitTitle() {
  const title = shell.dom.title;
  if (title.getAttribute('contenteditable') !== 'true') return;
  title.removeAttribute('contenteditable');
  const id = store.get().selectedId;
  const old = id ? store.nodeOf(id) : null;
  const name = title.textContent.trim();
  if (!id || !name || (old && old.name === name)) {
    if (old) title.textContent = old.name;
    return;
  }
  try {
    await api.rename(id, name);
    toast('已重命名');
    await G.appdata.reloadTree();
    shell.view.rebuild();
  } catch (err) {
    title.textContent = old ? old.name : '';
  }
}

G.appnode = { createNode, deleteSelected, beginTitleEdit, commitTitle };
})(window.Garden);
