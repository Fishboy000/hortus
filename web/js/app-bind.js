window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 界面接线：把 DOM 上的点击/输入/总线事件接到各功能模块。
// 这里只写「谁被点了 → 喊哪个模块」，业务一律在 app-* 与 components / views 里。
// 顶栏右侧只保留设置入口：AI 助手、主题切换等小功能一律进设置面板 / 左侧快捷区。

const { api } = G.api;
const store = G.store;
const shell = G.shell;
const { toast, debounce } = G.ui;
const $ = (id) => document.getElementById(id);

/* ---------------- 全局搜索 ---------------- */
/* 每次输入自增一个序号：慢的老请求回来时直接丢掉，别用旧结果盖住新输入
   （2026-11-28 体检 P2-19）。请求失败也不再伪装成「没有匹配」（P2-20）。
   列表外壳（.gs-* 行 + ↑↓/Enter/Esc）走 G.gslist，与图谱搜索共用一套。 */
let searchSeq = 0;

const runGlobalSearch = debounce(async (keyword) => {
  const q = keyword.trim();
  const seq = ++searchSeq;
  const dd = shell.dom.gsearchDd;
  if (!q) {
    G.gslist.hide(dd);
    return;
  }
  let hits = null;
  try {
    hits = await api.search(q, 8);
  } catch (err) {
    hits = null;                             // 失败由 api 层 toast，这里不装成空结果
  }
  if (seq !== searchSeq) return;             // 迟到的旧查询：输入已经变了
  if (hits === null) {
    G.gslist.hide(dd);
    return;
  }
  G.gslist.render(dd, hits.slice(0, 8).map(hitView), pickGlobal);
}, 200);

/* 一条命中怎么排成两行：白板写板名 + 挂在哪篇；路径/附件写附件名 + 路径。 */
function hitView(hit) {
  if (hit.matched_in === 'whiteboard') {
    return {
      key: hit.id,
      label: '白板「' + (hit.board_name || '未命名白板') + '」',
      sub: '在「' + (hit.name || '未命名节点') + '」下'
        + (hit.snippet ? ' · ' + hit.snippet : ''),
      matched_in: 'whiteboard',
      att_id: hit.att_id || '',
    };
  }
  if (hit.matched_in === 'path' || hit.matched_in === 'attachment') {
    return {
      key: hit.id,
      label: (hit.att_name ? '📎 ' : '') + hit.name,
      sub: hit.att_name ? hit.att_name + ' · ' + (hit.path || '') : (hit.path || ''),
    };
  }
  return { key: hit.id, label: hit.name };
}

async function pickGlobal(hit) {
  G.apptab.switchTab('edit');
  if (G.appnav.clearLevelFilter) G.appnav.clearLevelFilter();
  shell.dom.gsearch.value = '';
  const id = Number(hit.key);
  if (hit.matched_in === 'whiteboard' && hit.att_id) {
    /* 白板结果的目标是那块板，不是只打开归属节点：
       先走一次正常跳转（保留未保存守卫与导航栈），再把左树落进归属节点，
       最后直接打开白板。只 jumpNote 会停在归属节点的父级目录。 */
    if (!(await G.appnav.jumpNote(id))) return;
    if (G.appnav.enterNode) G.appnav.enterNode(id);
    if (G.whiteboard && G.whiteboard.open) {
      const opened = await G.whiteboard.open(hit.att_id).catch(() => false);
      if (!opened) G.ui.toast('白板打开失败');
    }
    return;
  }
  await G.appnav.jumpNote(id);
}

function bindGlobalSearch() {
  G.ui.on('gsearch', 'input', (event) => runGlobalSearch(event.target.value));
  G.gslist.bindKeys(shell.dom.gsearch, shell.dom.gsearchDd);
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
    if (act === 'new-note') return G.appnode.createNode();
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

G.appbind = { bindGlobalSearch, runGlobalSearch, bindActions, placeholder, bindTopbar,
  bindOutsideClose, bindSidebarFilter, bindAttachmentEvents };
})(window.Garden);
