// 启动装配：拿 DOM → 建对象 → 绑事件 → 拉数据 → 落到初始视图。
// 业务在 components / views，界面接线与状态在 app-*.js（G.shell / G.appdata / G.apptags /
// G.appside / G.apprail / G.appnode / G.appkeys / G.apptab / G.appnav / G.apptoc /
// G.appbind / G.appwire），本文件只保留 bootstrap 与整库级重拉。
// 结构与 demo 一致：顶栏（tabs / 全局搜索 / 标签 / 设置）、侧栏（轨道快捷区 + 树 + 最近 + 动作）、主区、右栏。

window.Garden = window.Garden || {};
(function (G) {
'use strict';
const store = G.store;
const shell = G.shell;
const { toast } = G.ui;

/* ---------------- 启动 ---------------- */
async function bootstrap() {
  shell.cacheDom();
  G.focustrap.init();          // aria-modal 浮层的焦点约束（只挂监听，不改组件开关）
  G.titlebar.init();               // frameless 壳的拖动/缩放/窗口按钮；浏览器模式静默退出
  shell.initTheme();
  if (G.mobile) G.mobile.init();   // 手机端：底部导航 + 抽屉；桌面端 init 内直接返回
  G.apprail.initRail();
  G.apprail.renderRail();
  G.appwire.initPanels();
  shell.editor = G.appwire.createEditor();

  // 后端 ui_state 到达后重放界面偏好：壳模式 private_mode 会清空 localStorage，
  // 没有这一次重放，右栏折叠 / 轨道配置 / 编辑模式每次启动都会回到默认。
  await G.persist.load().catch(() => {});
  G.features.refresh(shell.dom.railItems);
  G.apprail.settleRail(G.persist.readStr('dg-rail') === '1');
  shell.editor.mode = G.persist.readStr('dg-editmode') === 'edit' ? 'edit' : 'preview';

  shell.view = G.appwire.createView();
  G.appwire.initRightPanel();
  G.tagpanel.loadExpanded();
  G.editor.bindSaveShortcut(shell.editor);
  G.appwire.bindChrome();
  G.appwire.initCtx();
  if (G.encryption) {
    G.encryption.init({ onChange: () => reloadEncryptionView() });
  }

  // 手机端先用上次目录快照铺一屏，避免冷启动前几秒树/最近打开空白；随后真实数据覆盖
  const usedCache = !!(G.appdata.preloadCache && G.appdata.preloadCache());
  if (usedCache) paintCachedShell();
  await loadBootData(usedCache);
}

/* 首屏数据并行拉：首次安装/升级到固定端口后还没有快照，树一回来就立刻重画（抽屉开着
   也会就地填满），欢迎页只等树 + 最近 + 统计，不再被标签等旁路请求拖住；标签后台补齐
   后再启动自动同步。整树只画「缓存/首次结果」+「真实树返回」各一次，统计只拉一遍。 */
async function loadBootData(usedCache) {
  let treeOk = false;
  const treeP = G.appdata.reloadTree({ skipStatsSchedule: true }).then((ok) => {
    treeOk = !!ok;
    if (ok) G.appside.renderTree();
    return ok;
  });
  const recentP = G.appdata.loadRecentLib();
  const statsP = G.appdata.loadStats();
  const tagsP = G.appdata.loadTags();
  await Promise.all([treeP, recentP, statsP]);
  settleFirstScreen(usedCache, treeOk);
  await tagsP;
  if (G.settingsSyncAuto && G.settingsSyncAuto.onReady) G.settingsSyncAuto.onReady();
}

function paintCachedShell() {
  shell.view.navigate(null, { skipTree: true });
  G.appside.setSideView(G.persist.readStr(G.appside.SIDE_KEY, 'tree'), { skipTreeRender: true });
  G.appside.renderTree();               // 缓存树只画这一次，真实树回来再覆盖
  G.appside.refreshStar();
  if (G.mobile) G.mobile.syncNav();
}

function firstScreenNavigated() {
  const activeId = shell.editor ? shell.editor.nodeId : null;
  return (activeId !== null && activeId !== undefined)
    || (store.get().currentId !== null && store.get().currentId !== undefined);
}

function settleFirstScreen(usedCache, treeOk) {
  const navigated = firstScreenNavigated();
  if (usedCache && !navigated) {
    G.appside.refreshStar();
    if (G.welcome && G.welcome.repaintRecent) G.welcome.repaintRecent();
    if (G.mobile) G.mobile.syncNav();
  } else {
    if (!navigated) shell.view.showWelcome();
    if (!treeOk) G.appside.renderTree();   // 真实树失败时补失败卡；成功的话前面已画过
    if (!usedCache) {
      G.appside.setSideView(G.persist.readStr(G.appside.SIDE_KEY, 'tree'), { skipTreeRender: true });
    }
    G.appside.refreshStar();
    if (G.mobile) G.mobile.syncNav();
  }
}

/* 恢复备份后整库换掉：正文缓存作废，重拉树/统计/标签，回欢迎页。
   不整页刷新是因为登录门禁没有会话持久化，reload 会要求重新输口令。 */
async function reloadLibrary() {
  store.clearContents();
  shell.editor.clear();
  if (G.graphview && G.graphview.isOpen()) G.graphview.close();
  G.apptab.switchTab('edit');
  if (G.navhistory) G.navhistory.clear();       // 整库换掉，旧返回栈里的 id 不能再用
  // 标签筛选的命中 id 是照着旧库算的，整库换掉后必须清掉，否则左树会停在「没有匹配」
  if (store.get().activeTags.length) await G.apptags.applyTags([]);
  await G.appdata.loadAll();
  shell.view.navigate(null);
  G.appside.renderTree();
  G.appside.refreshStar();
}

/* 当前是否正处在编辑输入里：编辑模式或输入焦点/脏稿都算，同步刷新不能替换
   正文 textarea，否则光标、选区和焦点会瞬间丢，等同于打断正在写的字。 */
function editorBusy() {
  const ed = shell.editor;
  if (!ed) return false;
  if (ed.editing || ed.dirty || ed.saving) return true;
  const el = document.activeElement;
  const tag = el && el.tagName ? String(el.tagName) : '';
  return /^(INPUT|TEXTAREA)$/.test(tag) || !!(el && el.isContentEditable);
}

/* 互联同步写回后刷新数据但不跳回欢迎页：重拉树/统计，保留当前标签页与打开的正文。
   用户正在编辑时只刷新树/统计/标签，保留当前正文缓存与编辑器 DOM，不 flush、
   不 reload 当前笔记；等下次离开编辑态后的同步再刷新正文，避免打断输入。 */
async function refreshAfterSync(opts) {
  const active = document.querySelector('.tab.active');
  const tab = active ? active.dataset.tab : 'edit';
  const openId = shell.editor ? shell.editor.nodeId : null;
  const keepEditor = !!(opts && opts.preserveEditor) || editorBusy();
  store.clearContents(keepEditor ? openId : undefined);
  await G.appdata.reloadTree();
  G.appside.renderTree();
  G.appside.refreshStar();
  if (G.graphview && G.graphview.invalidate) G.graphview.invalidate();
  if (tab === 'edit' && openId !== null && openId !== undefined && !keepEditor) {
    const node = store.nodeOf(openId);
    if (node && G.editView && G.editView.reload) await G.editView.reload();
    else if (!node) shell.view.navigate(null);
  }
  if (G.appdata && G.appdata.loadStats) G.appdata.loadStats();
  if (G.appdata && G.appdata.loadTags) G.appdata.loadTags();
  if (G.appdata && G.appdata.loadRecentLib) {
    try { await G.appdata.loadRecentLib(); } catch (err) { /* 下次同步再刷 */ }
    if (G.appside && store.get().sideView === 'recent') G.appside.renderRecentView();
    if (G.welcome && G.welcome.repaintRecent) G.welcome.repaintRecent();
    if (G.appdata.saveCacheNow) G.appdata.saveCacheNow();
  }
}

/* 加解密 / 解锁 / 锁定后：树上的锁标记与当前正文都要换成新状态 */
let prevUnlocked = false;
async function reloadEncryptionView() {
  const unlocked = G.encryption ? G.encryption.state().unlocked : false;
  const openId = shell.editor.nodeId;
  if (prevUnlocked && !unlocked) {
    // 锁定瞬间：解锁期间看过的每一篇明文都还在缓存里，只清当前节点会漏给悬停卡/切回
    store.clearContents();
    shell.editor.clear();
  }
  prevUnlocked = unlocked;
  await G.appdata.reloadTree();
  G.appside.renderTree();
  const id = store.get().selectedId;
  const node = id === null || id === undefined
    ? (openId === null || openId === undefined ? null : store.nodeOf(openId))
    : store.nodeOf(id);
  if (!node) return;
  store.clearContent(node.id);
  await shell.view.select(node);
}

G.app = {
  jumpToNode: (id, opts) => G.appnav.jumpToNode(id, opts),
  switchTab: (tab) => G.apptab.switchTab(tab),
  openAttachments: (nodeId) => G.appnav.openAttachments(nodeId),
  openAttachmentLibrary: () => G.appnav.openAttachmentLibrary(),
  reloadLibrary,
  refreshAfterSync,
  flushEditor: () => shell.editor.flush(),
  syncTabs: (tab) => {
    document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === tab));
    if (G.gssearch && G.gssearch.refresh) G.gssearch.refresh();   // 场景变了：搜索列表的徽标跟着换
  },
};

/* 外部组件需要"打开某一篇"时（例如漫游）走这个唯一入口，见 app-nav.js::jumpToNode */
G.nav = { jumpToNode: (id, opts) => G.appnav.jumpToNode(id, opts) };

G.bridge.ready((ok) => {
  if (!ok) console.warn('[garden] bridge 未就绪', G.bridge.errors());
  bootstrap().catch((err) => {
    console.error('[garden] 启动失败', err);
    toast('启动失败，请看控制台');
  });
});
})(window.Garden);
