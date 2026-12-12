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

  await G.appdata.loadAll();
  shell.view.navigate(null);
  G.appside.renderTree();
  G.appside.setSideView(G.persist.readStr(G.appside.SIDE_KEY, 'tree'));
  G.appside.refreshStar();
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
  flushEditor: () => shell.editor.flush(),
  syncTabs: (tab) => document.querySelectorAll('.tab')
    .forEach((t) => t.classList.toggle('active', t.dataset.tab === tab)),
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
