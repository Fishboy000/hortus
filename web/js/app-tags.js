window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 标签筛选：顶栏下拉的开关、勾选、清除，以及标签改名/合并/删除后的筛选迁移。
// 下拉 DOM 与弹层分别在 components/tagpanel.js、tagmanage.js，这里只做接线。

const { api } = G.api;
const store = G.store;
const shell = G.shell;
const { toast } = G.ui;

function toggleTagPanel() {
  const panel = shell.dom.tagPanel;
  const open = panel.style.display === 'block';
  if (open) {
    panel.style.display = 'none';
    return;
  }
  G.tagpanel.render(panel, tagActions());
  panel.style.display = 'block';
}

function tagActions() {
  return {
    onToggle: (path) => toggleTag(path),
    onClear: () => applyTags([]),
    onRerender: rerenderTagPanel,
    onManage: openTagManager,
  };
}

function openTagManager() {
  if (!G.tagmanage) return;
  shell.dom.tagPanel.style.display = 'none';
  G.tagmanage.open({
    onChanged: handleTagsChanged,
    onClose: () => {
      // 延后一帧：关闭按钮的 click 还会冒泡到 bindOutsideClose，
      // 同步恢复会被那条「点到面板外就收起」的判断再关掉。
      setTimeout(() => {
        G.tagpanel.render(shell.dom.tagPanel, tagActions());
        shell.dom.tagPanel.style.display = 'block';
      }, 0);
    },
  });
}

/* 标签改名/合并/删除后：刷新树与标签面板，正在生效的筛选跟着迁移或丢弃 */
async function handleTagsChanged(change) {
  await G.appdata.loadTags();
  await G.appdata.reloadTree();
  const active = store.get().activeTags;
  const match = (path) => (tag) => tag === path || tag.startsWith(path + '/');
  const removed = change.paths || [change.path];
  const next = change.deleted
    ? active.filter((tag) => !removed.some((path) => match(path)(tag)))
    : active.map((tag) => (match(change.from)(tag)
      ? change.to + tag.slice(change.from.length)
      : tag));
  // 改名/删除后原路径可能整棵消失（如子标签被清空），失效的筛选直接摘掉，
  // 否则会出现「筛选中但标签已不存在」的空列表。
  const known = new Set();
  const walk = (nodes) => {
    for (const node of nodes || []) {
      known.add(node.path);
      walk(node.children);
    }
  };
  walk(store.get().tagTree);
  const pruned = [...new Set(next)].filter((tag) => known.has(tag));
  if (pruned.length) {
    await applyTags(pruned);     // 路径可能没变，但所属子标签变了，父级筛选要重算命中
  } else if (active.length) {
    await applyTags([]);
  } else {
    G.appside.renderTree();
    rerenderTagPanel();
  }
}

/* 重画标签下拉但保留滚动位置：勾选/展开深层节点后不应跳回顶部 */
function rerenderTagPanel() {
  const panel = shell.dom.tagPanel;
  if (panel.style.display !== 'block') return;
  const top = panel.scrollTop;
  G.tagpanel.render(panel, tagActions());
  panel.scrollTop = top;
}

async function toggleTag(path) {
  const cur = store.get().activeTags;
  const next = cur.includes(path) ? cur.filter((t) => t !== path) : [...cur, path];
  await applyTags(next);
}

async function applyTags(tags) {
  let hits = [];
  if (tags.length) {
    const res = await api.tagFilter(tags).catch(() => null);
    // 失败就整笔不动：筛选条件、按钮文案、命中集一律保持原样。
    // 否则会画成「已选 2 个标签 + 树 0 行」，看起来像「这些标签下没有笔记」，
    // 而真实情况只是这次请求没成功。
    if (!res) { toast('筛选请求失败，保持上一次结果'); return; }
    hits = res.ids || [];
  }
  store.setActiveTags(tags);
  shell.dom.tagBtn.textContent = tags.length ? `标签 · ${tags.length}` : '标签 ▾';
  shell.tagHits = hits;
  shell.view.renderCrumbs();
  G.appside.renderTree();
  rerenderTagPanel();                    // 勾选行高亮、头部「已选 N / 清除」立刻跟上
}

G.apptags = { toggleTagPanel, tagActions, openTagManager, handleTagsChanged,
  rerenderTagPanel, toggleTag, applyTags };
})(window.Garden);
