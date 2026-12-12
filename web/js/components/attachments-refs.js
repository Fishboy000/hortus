window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 附件引用徽标与「引用/归属变化后的精准刷新」。从 views/attachments.js 拆出，
// 避免那个文件顶破 300 红线（与 attachmenu.js 拆出的理由一致）。
// 这些函数统一挂到 G.attachpanel 上，供左栏总览 / 正文卡片 / 树内附件组复用。

const store = G.store;
const { el } = G.ui;

/* 引用徽标：树内附件组 / 正文卡片都复用这一份，别各抄一个（悬停说明引用自哪个节点） */
function refTag(item) {
  const tag = el('span', 'att-ref-tag', '引用');
  tag.title = item.node_name ? `引用自「${item.node_name}」` : '引用自其它节点';
  return tag;
}

/* 附件归属/引用变化后的统一刷新：重拉列表 + 正文附件区 + 树徽标（连带树内附件组）。
   参考文献写操作后只刷一处的话，另外两处会停在旧状态——「移除了引用，行还杵在那儿」。
   注：删除/移除引用已走 dropAfter/removeRefAfter 精准路径；本函数只剩导入等「新增」
   场景兜底——新增条目本地造不出完整数据，必须重拉。 */
function refreshAll() {
  if (G.attachpanel) G.attachpanel.refresh();
  if (G.attachview && G.attachview.reload) G.attachview.reload();
  if (G.appdata && G.appdata.refreshAttachmentCounts) G.appdata.refreshAttachmentCounts();
}

/* 精准移除后的统一刷新：删原件 / 摘引用成功后，三处各做局部剔除，不重拉整列表。
   - attachpanel.dropItem：本地 items 过滤 + paint
   - attachview.dropItem：正文区移除对应卡片
   - attachinline.dropItem：树内附件组移除对应行
   - 树徽标计数：走 refreshAttachmentBadges（只 patch 徽标，不重建附件组、不重拉左栏）
   删除原件（全局消失）与摘引用（仅当前节点消失）都走这里，调用方保证 itemId 正确。 */
function dropAfter(itemId) {
  if (G.attachpanel) G.attachpanel.dropItem(itemId);
  if (G.attachview && G.attachview.dropItem) G.attachview.dropItem(itemId);
  if (G.attachinline && G.attachinline.dropItem) G.attachinline.dropItem(itemId);
  if (G.appdata && G.appdata.refreshAttachmentBadges) G.appdata.refreshAttachmentBadges();
}

/* 移除引用的精准刷新：附件本体还在，只是从 ctx 节点的清单里摘掉。
   三个视图都必须只在「正显示 ctx 节点」时才剔除那条——附件在别的节点上
   （正文看的节点 / 树内附件组当前层）可能仍然是有效的原件或引用，无差别
   dropItem 会把它们误删。视图不在 ctx：那条引用在本视图仍然有效，不动。 */
function removeRefAfter(itemId, ctx) {
  if (G.attachpanel) {
    const v = G.attachpanel.getViewNodeId();
    if (String(v) === String(ctx)) G.attachpanel.dropItem(itemId);
  }
  if (G.attachview && G.attachview.dropItem) {
    const c = G.attachview.getCur ? G.attachview.getCur() : null;
    if (String(c) === String(ctx)) G.attachview.dropItem(itemId);
  }
  if (G.attachinline && G.attachinline.dropItem) {
    if (String(store.get().currentId) === String(ctx)) G.attachinline.dropItem(itemId);
  }
  if (G.appdata && G.appdata.refreshAttachmentBadges) G.appdata.refreshAttachmentBadges();
}

/* 添加引用的精准刷新：把附件挂到 targetId 名下。只有「正显示 targetId」的视图
   才需要重拉（列表多了一条引用）；其它视图那条引用不会出现，什么都不用动。
   树徽标计数照常就地 patch。 */
function addRefAfter(targetId) {
  if (G.attachpanel) {
    const v = G.attachpanel.getViewNodeId();
    if (String(v) === String(targetId)) G.attachpanel.refresh();
  }
  if (G.attachview) {
    const c = G.attachview.getCur ? G.attachview.getCur() : null;
    if (String(c) === String(targetId)) G.attachview.reload();
  }
  // 树内附件组跟随 currentId：目标节点恰是当前层时才重画
  if (G.attachinline && String(store.get().currentId) === String(targetId)) {
    G.attachinline.refresh ? G.attachinline.refresh() : null;
  }
  if (G.appdata && G.appdata.refreshAttachmentBadges) G.appdata.refreshAttachmentBadges();
}

/* 改挂引用的精准刷新：从 fromId 摘、挂到 targetId。
   - 视图在 fromId：那条引用没了 → dropItem
   - 视图在 targetId：多了一条引用 → 重拉
   - 视图在别处：不动
   树徽标计数照常就地 patch（fromId 减、targetId 增都反映在 patch 里）。 */
function rehangRefAfter(itemId, fromId, targetId) {
  if (G.attachpanel) {
    const v = G.attachpanel.getViewNodeId();
    if (String(v) === String(fromId)) G.attachpanel.dropItem(itemId);
    else if (String(v) === String(targetId)) G.attachpanel.refresh();
  }
  if (G.attachview) {
    const c = G.attachview.getCur ? G.attachview.getCur() : null;
    if (String(c) === String(fromId)) G.attachview.dropItem(itemId);
    else if (String(c) === String(targetId)) G.attachview.reload();
  }
  if (G.attachinline) {
    if (String(store.get().currentId) === String(fromId)) G.attachinline.dropItem(itemId);
    else if (String(store.get().currentId) === String(targetId)
      && G.attachinline.refresh) G.attachinline.refresh();
  }
  if (G.appdata && G.appdata.refreshAttachmentBadges) G.appdata.refreshAttachmentBadges();
}

// 挂回 G.attachpanel：views/attachments.js 先建面板，这里再补引用相关的 6 个方法。
// 加载顺序在 index.html 里保证：attachments.js 之后、attachmenu.js 之前。
if (G.attachpanel) {
  G.attachpanel.refTag = refTag;
  G.attachpanel.refreshAll = refreshAll;
  G.attachpanel.dropAfter = dropAfter;
  G.attachpanel.removeRefAfter = removeRefAfter;
  G.attachpanel.addRefAfter = addRefAfter;
  G.attachpanel.rehangRefAfter = rehangRefAfter;
}
G.attachmentsRefs = { refTag, refreshAll, dropAfter, removeRefAfter, addRefAfter, rehangRefAfter };
})(window.Garden);
