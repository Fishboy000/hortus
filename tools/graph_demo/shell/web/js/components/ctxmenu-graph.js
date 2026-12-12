window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 图谱右键菜单 + 就地操作：菜单项只描述「有什么」，动作在下面的函数里。
// 口径（2026-10-29 二次拍板）：只做目标节点自身的事，而且全程留在图谱页，不关图跳回编辑器。
// 需要树配合的动作（改名/新建/收藏/回收站）调 ctxActions 或 api，再同步图谱节点；
// 改名与收藏只重贴单个节点，不重建布局，也不会冲掉单击高亮的 hit/near/dim。

const { api } = G.api;
const SEP = { sep: true };
const GHOST = 'd:';

/* 命中节点圆或标签 → 节点菜单；幽灵节点单独一套；其余（空白/连线）→ 视图菜单 */
function build(event) {
  const hit = event.target.closest ? event.target.closest('[data-node-id]') : null;
  const d = hit ? G.graphview.nodeOf(hit.dataset.nodeId) : null;
  if (!d) return { items: blankItems() };
  return { items: nodeItems(d), mark: nodeEl(hit) };
}

/* mark 要高亮的是圆（.ctx-on 只定义在 .gv-node 上）：右键落在标签或徽标上时换回同 id 的圆。
   徽标现在是 <g> 包 rect + text，命中的是最里层那个 rect ⇒ 先顺 closest 找回带 id 的容器。 */
function nodeEl(hit) {
  if (!hit || hit.tagName === 'circle') return hit;
  const svg = hit.ownerSVGElement;
  if (!svg) return hit;
  const owner = hit.closest ? hit.closest('[data-node-id]') : null;
  const id = String((owner && owner.dataset.nodeId) || hit.dataset.nodeId);
  return Array.prototype.find.call(svg.querySelectorAll('circle[data-node-id]'),
    (one) => one.dataset.nodeId === id) || hit;
}

function ghostItems(d) {
  const act = G.ctxActions;
  return [
    { id: 'open', icon: '↗', label: '打开笔记', disabled: true, why: '幽灵节点：没有对应笔记' },
    SEP,
    { id: 'copyRef', icon: '🔗', label: '复制引用名', run: () => act.copyRef(d) },
  ];
}

function nodeItems(d) {
  if (String(d.id).indexOf(GHOST) === 0) return ghostItems(d);
  const act = G.ctxActions;
  const tree = G.store.nodeOf(d.id);
  const starred = !!(tree || d).is_starred;
  return [
    { id: 'open', icon: '↗', label: '打开笔记', run: () => G.app.jumpToNode(d.id, { backGraph: true }) },
    SEP,
    { id: 'newChild', icon: '📁', label: '新建子项', run: () => createChild(d) },
    SEP,
    { id: 'rename', icon: '✏️', label: '重命名', run: () => renameNode(d) },
    { id: 'star', icon: starred ? '★' : '☆', label: starred ? '取消收藏' : '收藏',
      run: () => toggleStar(d) },
    { id: 'tags', icon: '▤', label: '编辑标签…', run: () => editTags(d) },
    SEP,
    { id: 'copyRef', icon: '🔗', label: '复制引用名', run: () => act.copyRef(tree || d) },
    { id: 'copyPath', icon: '⌘', label: '复制路径', run: () => act.copyPath(tree || d) },
    SEP,
    { id: 'trash', icon: '🗑', label: '放入回收站', danger: true, run: () => trashNode(d) },
  ];
}

/* ---------------- 就地操作（不关图） ---------------- */

async function renameNode(d) {
  promptBox({ title: `重命名「${d.name}」`, value: d.name, okText: '保存',
    onOk: async (next, ui) => {
      if (next === d.name) { ui.close(); return true; }
      const res = await api.rename(d.id, next).catch(() => null);
      if (!res) return false;                // api 层已 toast
      ui.close();
      G.graphrender.setName(d.id, next);
      await G.ctxActions.refreshTree();      // 树里的名字也要换，重拉一次
      G.ui.toast('已重命名');
      return true;
    } });
}

async function createChild(d) {
  promptBox({ title: '新建子项', value: '未命名', okText: '创建',
    onOk: async (name, ui) => {
      const node = await api.create(name, d.id, 'folder').catch(() => null);
      if (!node) return false;
      ui.close();
      await G.ctxActions.refreshTree();
      await G.graphview.reload();            // 新节点没有坐标，只能重新装配
      G.ui.toast('已新建');
      return true;
    } });
}

async function toggleStar(d) {
  await G.ctxActions.toggleStar(G.store.nodeOf(d.id) || d);
  const fresh = G.store.nodeOf(d.id);
  if (!fresh) return;                        // 拿不到树节点就无法确认成功，保持原样
  d.is_starred = fresh.is_starred;
  G.graphrender.setStarred(d.id, fresh.is_starred);
}

function editTags(d) {
  // 传树节点：onSaved 把标签写回它并 notify，views/graph.js 的订阅随后同步面板
  G.ctxActions.editTags(G.store.nodeOf(d.id) || d);
}

async function trashNode(d) {
  await G.ctxActions.trashNode(G.store.nodeOf(d.id) || d);
  if (!G.store.nodeOf(d.id)) {
    // 面板正开着这个节点：它马上要从图里消失，先收面板再重拉
    if (String(G.graphpanel.shownId()) === String(d.id)) G.graphpanel.hide();
    await G.graphview.reload();             // 节点和边一起消失
  }
}

/* 轻量输入框：复用 ctxdlg 外壳，只往 body 里放一个 input。
   onOk 返回 false 表示失败/未保存，按钮恢复可点、弹层留着。 */
function promptBox(conf) {
  const ui = G.ctxmenuDialog.open({
    title: conf.title, okText: conf.okText, hint: 'Enter 确认 · Esc 取消',
  });
  const input = document.createElement('input');
  input.className = 'gv-input';
  input.value = conf.value || '';
  ui.body.appendChild(input);
  input.focus();
  input.select();

  const submit = async () => {
    if (ui.okBtn.disabled) return;            // 请求在路上时连按 Enter 不重复提交
    const next = input.value.trim();
    if (!next) { input.focus(); return; }
    ui.okBtn.disabled = true;
    if (!(await conf.onOk(next, ui))) ui.okBtn.disabled = false;
  };
  input.addEventListener('keydown', (event) => {
    event.stopPropagation();
    if (event.key === 'Enter') { event.preventDefault(); submit(); }
    else if (event.key === 'Escape') { event.preventDefault(); ui.close(); }
  });
  ui.okBtn.addEventListener('click', submit);
  return ui;
}

function blankItems() {
  return [
    { id: 'fit', icon: '⤢', label: '适配视图', run: () => G.graphrender.fit() },
    { id: 'relayout', icon: '↻', label: '重置视图',
      run: () => { if (!G.graphrender.relayout()) G.ui.toast('图还没画出来'); } },
    SEP,
    { id: 'reload', icon: '⟳', label: '刷新数据', run: () => G.graphview.reload() },
  ];
}

G.ctxmenuGraph = { build };
})(window.Garden);
