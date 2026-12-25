window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 装配各子系统：把 DOM 引用与回调交出去，让组件之间不互相认识。
// 单个 create / init 保持一屏内可读，启动顺序由 app.js::bootstrap 决定。

const { api } = G.api;
const store = G.store;
const shell = G.shell;
const { toast } = G.ui;

function initPanels() {
  G.settings.init({
    getTheme: () => document.documentElement.dataset.theme,
    onFeaturesChanged: () => G.apprail.renderRail(),
  });
  G.trashpanel.init({
    onRestored: async () => {
      await G.appdata.reloadTree();
      G.appside.renderTree();               // reloadTree 只换数据，不重画左树
      if (G.graphview && G.graphview.isOpen()) await G.graphview.reload();
    },
  });
  if (G.attachpanel) G.attachpanel.init();
}

function createEditor() {
  return new G.editor.Editor({
    bodyEl: shell.dom.body,
    /* 保存成功后必须把正文写回前端缓存：ensureContent 只在「首次打开该节点」时读一次库，
       不回写的话切走再切回来会读到旧文本（新建笔记就是空串）——看着像笔记丢了，
       再一打字还会把旧文本覆盖回磁盘。后端没响应（null）要当失败抛出去，别假装已保存。 */
    onSave: async (id, text) => {
      const res = await api.save(id, text);
      if (!res) throw new Error('后端无响应，正文未保存');
      G.store.setContent(id, text);
      // 正文可能新增/删掉 [[链接]]，图谱的引用边要等下次进入时重算
      if (G.graphview) G.graphview.invalidate();
      // 首页/统计页的字数跟着刷新；自动保存很密，内部已做 300ms 合并
      G.appdata.scheduleStatsRefresh();
      return res;
    },
    onStatus: (kind) => {
      // 标题下的字数跟正文走：打字时 150ms 合并重算，落盘后再对一次
      if (kind === 'typing') G.editView.scheduleHead();
      if (kind === 'saved') G.editView.refreshHead();
      if (kind === 'error') toast('保存失败，请查看后端日志');
    },
    onSelect: () => G.editView.scheduleHead(),
    renderPreview: () => G.editView.renderPreview(),
  });
}

function createView() {
  return G.editView.createView({
    bodyEl: shell.dom.body,
    editor: shell.editor,
    crumbsEl: shell.dom.crumbs,
    titleEl: shell.dom.title,
    metaEl: shell.dom.meta,
    modeToggleEl: shell.dom.modeToggle,
    treeEl: shell.dom.tree,
    onRenderTree: () => G.appside.renderTree(),
    onRenderRecent: () => G.appside.refreshSide(),
    onToggleTag: (path) => G.apptags.toggleTag(path),
    onClearTags: () => G.apptags.applyTags([]),
    onWrite: () => G.shell.setMode('edit'),          // 概览/空态里的「写点什么 →」
  });
}

function initRightPanel() {
  G.rightpanel.init({
    onToc: (heading) => {
      if (shell.editor.editing) G.shell.setMode('preview');
      G.apptoc.scrollToHeading(heading);
    },
    onJump: (id) => G.appnav.jumpNote(id),
  });
}

function bindChrome() {
  G.appbind.bindTopbar();
  G.appbind.bindActions();
  G.appbind.bindOutsideClose();
  G.appbind.bindSidebarFilter();
  G.appkeys.bindKeys();
  if (G.moveundo) G.moveundo.init();
  G.appbind.bindGlobalSearch();
  G.appbind.bindAttachmentEvents();
  G.appbind.bindAgentEvents();
  G.deselect.bind();                               // 点空白取消选择（左树行外 / 正文块外的留白）
}

/* 右键菜单：只在树容器上拦默认菜单，正文区照旧（编辑器里要能右键复制粘贴） */
function initCtx() {
  G.ctxActions.bind({
    view: shell.view,
    treeEl: shell.dom.tree,
    renderTree: G.appside.renderTree,
    reloadTree: G.appdata.reloadTree,
    refreshStar: G.appside.refreshStar,
    renderFavView: G.appside.renderFavView,
    loadTags: G.appdata.loadTags,
    applyTags: G.apptags.applyTags,
  });
  G.ctxmenu.init();
  if (G.ctxmenuRead) G.ctxmenuRead.bind(shell.dom.body);
  if (G.nodemulti) G.nodemulti.bind({ treeEl: shell.dom.tree });
  G.ctxmenu.bind(shell.dom.tree, (event) => {
    const row = event.target.closest('.node');
    const node = row ? store.nodeOf(Number(row.dataset.id)) : null;
    if (!node) return { items: G.ctxmenuBlank.items() };
    // 右键落在选中集里 → 按整组出菜单；落在外面 → 先收窄成单选（桌面系统的老习惯）
    if (G.nodemulti && G.nodemulti.size() > 1 && G.nodemulti.has(node.id)) {
      return { items: G.ctxmenuNodes.items(G.nodemulti.nodes()), mark: row };
    }
    if (G.nodemulti) G.nodemulti.only(node.id);
    return { items: G.ctxmenuNode.items(node), mark: row };
  });
}

G.appwire = { initPanels, createEditor, createView, initRightPanel, bindChrome, initCtx };
})(window.Garden);
