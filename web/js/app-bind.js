window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 界面接线：把 DOM 上的点击/输入/总线事件接到各功能模块。
// 这里只写「谁被点了 → 喊哪个模块」，业务一律在 app-* 与 components / views 里。
// 顶栏右侧只保留设置入口：AI 助手、主题切换等小功能一律进设置面板 / 左侧快捷区。

const store = G.store;
const shell = G.shell;
const { toast } = G.ui;
const $ = (id) => document.getElementById(id);

/* ---------------- 全局搜索 ---------------- */
/* 取数 / 列表 / 点了去哪都在 components/gssearch.js（笔记页与知识图谱共用一套）：
   这里只把顶栏输入框接给它。 */
function bindGlobalSearch() {
  G.gssearch.init({ input: shell.dom.gsearch, dd: shell.dom.gsearchDd });
}

function bindActions() {
  document.addEventListener('click', (event) => {
    const target = event.target.closest('[data-act]');
    if (!target) return;
    const act = target.dataset.act;
    if (act === 'switchTab') return G.apptab.switchTab(target.dataset.tab);
    if (act === 'mode') return G.shell.setMode(target.dataset.mode);
    if (act === 'settings') return G.settings.toggle();
    if (act === 'ext') return G.toolbox.open();
    if (act === 'backGraph') return G.apptab.openGraphFromNote();
    if (act === 'navBack') return G.appnav.backNote();
    if (act === 'star') {
      /* 先读旧状态再切换：原本没收藏 → 这次是「加入」，爆粒子；否则只收缩 */
      const wasOn = target.classList.contains('on');
      G.appside.starCurrentNode();
      G.appside.starFeedback(!wasOn);
      return;
    }
    if (act === 'rpSection') return G.rightpanel.toggleSection(target.dataset.which);
    if (act === 'new') return G.whiteboard ? G.whiteboard.chooser() : G.appnode.createNode();
    if (act === 'trash') return G.trashpanel.toggle();
    if (act === 'quicknote') {
      shell.dom.moreMenu.style.display = 'none';
      return G.quicknote.open();
    }
    if (act === 'history') {
      shell.dom.moreMenu.style.display = 'none';
      return G.historyPanel.open({ global: true });
    }
    if (act === 'wander') return G.wander.next();
    return placeholder(act);
  });
}

function placeholder(act) {
  const text = {
    ai: 'AI 助手待接入数据层',
  }[act];
  if (text) toast(text);
}

function bindTopbar() {
  G.ui.on('tagBtn', 'click', (event) => {
    event.stopPropagation();
    G.apptags.toggleTagPanel();
  });
  G.ui.on('railToggle', 'click', () => G.apprail.toggleRail());
  G.ui.on('moreBtn', 'click', (event) => {
    event.stopPropagation();
    G.apprail.toggleMoreMenu();
  });
  /* 顶栏两个下拉（更多菜单 / 标签面板）也吃 Esc：不拦的话 Esc 会穿透成「返回上一级」，
     菜单还留在屏幕上（2026-11-15 实测）。只在下拉真开着时才拦。 */
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (shell.dom.moreMenu.style.display === 'block') {
      event.preventDefault();
      event.stopPropagation();
      shell.dom.moreMenu.style.display = 'none';
      return;
    }
    if (shell.dom.tagPanel.style.display === 'block') {
      event.preventDefault();
      event.stopPropagation();
      G.apptags.toggleTagPanel();
    }
  });
  G.ui.on('rpToggle', 'click', () => G.rightpanel.togglePanel());
  G.ui.on('rpMobileBtn', 'click', () => G.rightpanel.togglePanel());
  /* 园丁入口：顶栏常驻，左轨道按钮同一入口（轨道配置可能没加 ai，顶栏保证可见） */
  const aiBtn = $('aiBtn');
  if (aiBtn) aiBtn.addEventListener('click', () => { if (G.gardener) G.gardener.open(); });
  bindFlower();
  if (G.graphkeys) G.graphkeys.bind();   // 图谱的 +/− 与 Esc 分层（window 级，视图没开时自动让路）
}

/* 像素花的生长动效：指针进到花上时整株长一遍。花现在在主区文本编辑区的欢迎页上
   （.welcome .big），顶栏已改回带底板的方图标，那里没有花。
   用 document 上的 mouseover 做委托，不逐个绑 mouseenter：欢迎页每次 paint() 都把
   innerHTML 整段重建，绑在节点上的监听会跟着旧节点一起丢掉；而 mouseenter 不冒泡、
   没法委托，所以取会冒泡的 mouseover。花内部的块之间移动会连发 mouseover
   （relatedTarget 也在花里），用 contains 挡掉，否则一进花就被自己打断重播。
   不用 CSS 的 :hover 驱动 —— 那样鼠标一移开动画就被掐断，花会在半开状态直接跳回完整，
   路过一下就能撞见这个跳变。改成加类：一旦起跑就跑到底。
   正在跑的时候不重入，否则中途重播会看到「花先没了、再从一半开始」。 */
function bindFlower() {
  document.addEventListener('mouseover', (event) => {
    const flower = event.target.closest && event.target.closest('.flower');
    if (!flower) return;
    if (event.relatedTarget && flower.contains(event.relatedTarget)) return;
    const busy = flower.getAnimations({ subtree: true })
      .some((a) => a.playState === 'running');
    if (busy) return;
    flower.classList.remove('bf-play');
    void flower.getBoundingClientRect();       // 强制回流，同一个动画才能重播
    flower.classList.add('bf-play');
  });
}

function bindOutsideClose() {
  document.addEventListener('click', (event) => {
    if (shell.dom.tagPanel.style.display === 'block'
      && !shell.dom.tagPanel.contains(event.target) && !shell.dom.tagBtn.contains(event.target)) {
      shell.dom.tagPanel.style.display = 'none';
    }
    if (shell.dom.moreMenu.style.display === 'block'
      && !shell.dom.moreMenu.contains(event.target) && !$('moreBtn').contains(event.target)) {
      shell.dom.moreMenu.style.display = 'none';
    }
  });
}

function bindSidebarFilter() {
  // 树有几百行时逐行写 display 会整树回流；filter 先存，重画并到 180ms 后。
  // 走 appside.applyFilter 而不是直接 filterRows：折叠层里的命中得先把祖先展开，
  // 否则只过滤「已经画出来的行」，收起着的层照样搜不到。
  const runFilter = G.ui.debounce((q) => G.appside.applyFilter(q), 180);
  G.ui.on('search', 'input', (event) => {
    const q = event.target.value;
    store.setFilter(q);
    runFilter(q);
  });
}

/* 后端每次附件写操作 / 应用提案都会推 attachments:changed：
   徽标、附件列表、正文末尾的概览都要跟着走，否则界面停在旧状态。 */
function bindAttachmentEvents() {
  G.bus.bus.on('attachments:changed', (data) => {
    G.appdata.refreshAttachmentCounts();
    // 认编辑器载入的这篇，不认 selectedId：正文区画的就是它，选中项未必对得上
    if (shell.editor && !shell.editor.editing && shell.editor.nodeId != null) {
      G.editView.renderPreview();
    }
    // 附件改名 / 移动：后端补了磁盘上的画布卡，开着的白板内存也要跟着换，
    // 否则下一次存盘又把旧路径写回去（左栏引用跟着认不出、整栏被清）。
    const wb = G.whiteboard;
    if (!wb || !wb.isActive || !wb.isActive() || !wb.relinkRefs) return;
    if (data && data.old_rel && data.rel) wb.relinkRefs(data.old_rel, data.rel);
    // 对账认领（软件外改名）一次可能改好几条，事件用 relinks 数组一次给全
    for (const pair of (data && data.relinks) || []) {
      if (pair && pair.old && pair.rel) wb.relinkRefs(pair.old, pair.rel);
    }
  });
}

/* 外部 agent 写 / 删之后：树与统计要跟着变；当前打开的这篇若被改，
   清掉正文缓存再重载（不清缓存的话，切走再切回来还是旧文本）。
   编辑态有未保存草稿时不重载——openNode 会先 flush，旧草稿会把刚写进来的正文盖掉。 */
function bindAgentEvents() {
  G.bus.bus.on('agent:changed', async (data) => {
    const ids = ((data && data.ids) || []).map(Number).filter((id) => Number.isFinite(id));
    for (const id of ids) store.clearContent(id);
    try {
      await G.appdata.reloadTree();
      G.appside.renderTree();
      await G.appdata.loadStats();
      await G.appdata.refreshAttachmentCounts();
    } catch (err) {
      console.warn('[agent] 刷新界面失败', err);
    }
    const editor = shell.editor;
    if (!editor || editor.nodeId === null || editor.nodeId === undefined) return;
    if (!ids.includes(Number(editor.nodeId))) return;
    if (data && data.deleted) {
      toast('这篇已被外部删除');
      if (data.parent_id !== null && data.parent_id !== undefined) {
        await G.appnav.jumpToNode(Number(data.parent_id));
      }
      return;
    }
    if (editor.dirty) {
      toast('外部刚改过这篇，你的编辑还没保存；先保存再刷新');
      return;
    }
    await G.editView.reload();
  });
}

G.appbind = { bindGlobalSearch, bindActions, placeholder, bindTopbar,
  bindOutsideClose, bindSidebarFilter, bindAttachmentEvents, bindAgentEvents };
})(window.Garden);
