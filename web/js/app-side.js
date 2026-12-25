window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 左栏：树视图 + 「最近访问 / 收藏 / 附件」四个互斥视图的切换与重画，外加星标按钮。
// 行的渲染在 components/sidebar.js 与 leftviews.js，这里只管「当前显示哪个、什么时候重画」。

const store = G.store;
const shell = G.shell;
const { toast } = G.ui;

/* ---------------- 侧栏树 ---------------- */
const sidebarActions = {
  onSelect: (node, event) => {
    // Ctrl/⌘ 增删、Shift 范围：只改高亮，**不换正文**——view.select 会 flush 编辑器
    // 再拉一遍正文，每按一次 Ctrl 就换一次正文是不能接受的。
    if (event && (event.ctrlKey || event.metaKey || event.shiftKey)) {
      if (G.nodemulti) G.nodemulti.pick(node, event);
      return;
    }
    if (G.nodemulti) G.nodemulti.only(node.id);
    shell.view.select(node);
  },
  onEnter: (id) => {
    if (G.nodemulti) G.nodemulti.clear();          // 进入另一层了，旧的选择不该跟着走
    shell.view.navigate(id, { keepPreviewBack: true });
  },
  onRerender: () => renderTree(),
  onHover: (node, row) => {
    if (G.treedrag && G.treedrag.isDragging()) return;    // 拖动中不弹悬停卡，会挡住落点
    clearTimeout(shell.hoverTimer);
    shell.hoverTimer = setTimeout(() => G.hovercard.show(node, row), 250);
  },
  onLeave: () => {
    clearTimeout(shell.hoverTimer);
    G.hovercard.hide();
  },
  // 首帧树没拿到时失败卡上的重试：重读一次，读到了 renderTree 自会把卡片换成真列表
  onRetryTree: async () => {
    await G.appdata.reloadTree();
    renderTree();
  },
};

function renderTree() {
  G.sidebar.renderTree(shell.dom.tree, { ...sidebarActions, tagHits: shell.tagHits });
  if (store.get().filterQ) G.treefilter.filterRows(shell.dom.tree, store.get().filterQ);
  // 拖动中树被重画（悬停自动展开会走到这里）：把源行标记与落点重新贴回去
  if (G.treedrag) G.treedrag.resync();
  if (G.nodemulti) G.nodemulti.pruneMissing();       // 已经搬走/删掉的 id 不能留在选择集里
}

/* 过滤入口：先在数据侧把命中节点的祖先链展开（折叠层里的命中原本不在 DOM 里），
   再套逐行过滤。「展开集合没变」是敲字过程中的常态，这时只走 filterRows 的轻路径，
   别让每敲一个字都重建一次树——重画会顶掉悬停态、收起动画与拖拽落点。 */
function applyFilter(keyword) {
  if (G.treefilter.expandToMatches(keyword)) {
    renderTree();                                    // 内部已按 store.filterQ 再套一次 filterRows
    return;
  }
  G.treefilter.filterRows(shell.dom.tree, keyword);
}

/* ---------------- 左栏视图：树 / 最近访问 / 收藏 ---------------- */
const SIDE_KEY = 'dg-side';

const sideRowActions = {
  onOpen: (node) => {
    recentSeq += 1;                       // 已经点开了：在途的「重拉库顺序」不许再回来重排
    // 单击只是高亮预览：从欢迎页来时先不亮返回按钮，等双击定位到目标路径再亮
    return G.appnav.jumpNote(node.id, { preview: true });
  },
  // 双击 = 回到树里定位：切到树视图，并进入该节点的父文件夹
  onEnter: (node) => {
    setSideView('tree');
    const parent = store.get().parentOf.get(node.id);
    shell.view.navigate(parent === undefined ? null : parent, { keepPreviewBack: true });
  },
};

function renderRecentView() {
  G.leftviews.renderRecent(shell.dom.recentList, shell.dom.recentCount, sideRowActions,
    shell.prefs.recentLimit);
}

function renderFavView() {
  G.leftviews.renderStarred(shell.dom.favList, shell.dom.favCount, sideRowActions);
}

/* 进「历史浏览」= 重新认一次顺序：先按手上数据画一屏（别等网络空着），同时把库里的
   recent_nodes 重拉一遍——它只有启动时读过，不同步的话「切走再回来」也看不到刚点过的
   那条排到前面。recentSeq 挡住迟到的那次：人要是在这几十毫秒里已经点了某一行，
   列表就不再动，免得正好把行抽走。 */
let recentSeq = 0;

async function enterRecent() {
  const seq = ++recentSeq;
  G.leftviews.resetOrder();
  renderRecentView();
  await G.appdata.loadRecentLib();
  if (seq !== recentSeq || store.get().sideView !== 'recent') return;
  G.leftviews.resetOrder();
  renderRecentView();
}

/* 视图顺序决定滑入方向：越靠右越「深入」，向右滑；反之向左滑 */
const SIDE_ORDER = { tree: 0, recent: 1, fav: 2, attachments: 3 };
const SIDE_EL = { tree: 'sideTree', recent: 'sideRecent', fav: 'sideFav', attachments: 'sideAttach' };

function animateSideView(mode, prevMode) {
  if (!prevMode || prevMode === mode) return;      // 首次进入不播动画
  const host = shell.dom[SIDE_EL[mode]];
  if (!host) return;
  const forward = (SIDE_ORDER[mode] || 0) >= (SIDE_ORDER[prevMode] || 0);
  host.classList.remove('anim-forward', 'anim-back');
  void host.offsetWidth;                           // 强制重排，让同一动画能连续触发
  host.classList.add(forward ? 'anim-forward' : 'anim-back');
}

function setSideView(mode, opts) {
  const prev = store.get().sideView;
  const same = prev === mode;
  G.apprail.expandRail();
  store.setSideView(mode);
  shell.dom.sideTree.hidden = mode !== 'tree';
  shell.dom.sideRecent.hidden = mode !== 'recent';
  shell.dom.sideFav.hidden = mode !== 'fav';
  shell.dom.sideAttach.hidden = mode !== 'attachments';
  G.features.setActive(mode);
  G.apprail.renderRail({ animate: !!prev && prev !== mode });   // 换视图才滑；启动恢复直接落位
  if (mode === 'tree') {
    if (same) {
      // 再点一次「树」= 左栏回到根目录（内容区不动，和 demo 的行为一致）
      store.setCurrent(null);
      G.sidebar.resetExpanded();
      shell.view.renderCrumbs();
      renderTree();
    } else if (!(opts && opts.skipTreeRender)) {
      renderTree();                    // 启动首屏已经画过树时跳过这一次重复整树重画
    }
  } else if (mode === 'recent') {
    if (same) renderRecentView();      // 再点一次「历史浏览」：只重画，顺序仍冻结
    else enterRecent();                // 真进来：顺序解冻 + 重拉库里的最近访问
  } else if (mode === 'fav') {
    renderFavView();
  } else if (mode === 'attachments' && G.attachpanel) {
    G.attachpanel.enter();          // 进视图才重算范围；同屏刷新走 render()
  }
  animateSideView(mode, prev);
  G.persist.set(SIDE_KEY, mode);
  refreshStar();
}

/* 打开节点之后：刷新星标按钮 + 当前列表的高亮 + 最近访问 */
function refreshSide() {
  refreshStar();
  G.leftviews.markActive();
  if (store.get().sideView === 'recent') renderRecentView();
  else if (store.get().sideView === 'attachments' && G.attachpanel) G.attachpanel.render();
}

function refreshStar() {
  if (!shell.dom.starBtn) return;
  const node = store.get().selectedId ? store.nodeOf(store.get().selectedId) : null;
  shell.dom.starBtn.style.display = node ? '' : 'none';
  const on = !!(node && node.is_starred);
  /* 图标写在 .star-ico 里，配合 microfx.css 的缩放动画；取不到就退回按钮本身 */
  const ico = shell.dom.starBtn.querySelector('.star-ico');
  if (ico) G.icons.fill(ico, 'star', 15, { bold: on });
  else G.icons.fill(shell.dom.starBtn, 'star', 15, { bold: on });
  shell.dom.starBtn.title = on ? '取消收藏' : '加入收藏';
  shell.dom.starBtn.classList.toggle('on', on);
}

/* 收藏星反馈：加入时图标放大回弹 + 四周迸发一圈粒子；取消只做收缩回弹。
   取消不放烟花是语义问题——取消收藏被庆祝会读起来像反了。
   粒子挂在 body 上，WAAPI 播完 onfinish 自删，不累积节点。 */
function starFeedback(adding) {
  const b = shell.dom.starBtn;
  if (!b || b.style.display === 'none') return;
  const ico = b.querySelector('.star-ico');
  if (ico) {
    ico.classList.remove('pop', 'shrink');
    void ico.offsetWidth;               /* 强制重排，连点也能重播动画 */
    ico.classList.add(adding ? 'pop' : 'shrink');
  }
  if (adding) G.starfx.burst(b);
}

/* 星标只有一份实现：右键菜单里的 G.ctxActions.toggleStar（components/ctxmenu-actions.js）。
   内容区 ☆ 也调它，这里不再重复一份。 */
function starCurrentNode() {
  const id = store.get().selectedId;
  const node = id ? store.nodeOf(id) : null;
  if (!node) return toast('先选中一个节点');
  return G.ctxActions.toggleStar(node);
}

G.appside = { sidebarActions, renderTree, applyFilter, SIDE_KEY, sideRowActions, renderRecentView,
  renderFavView, animateSideView, setSideView, refreshSide, refreshStar, starCurrentNode,
  starFeedback };
})(window.Garden);
