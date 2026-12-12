window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 回收站顶部「笔记 / 附件」两个 tab 的外观与点击。只管 UI 状态——徽标、空侧可点、
// 选中、非 Windows 时隐藏附件 tab——不碰渲染。视图状态归 trashpanel 管，这里
// 点一下只把「要切到哪一侧」经 onSwitch 报回去。

let refs = null;
let hooks = null;

function init(elRefs, h) {
  refs = elRefs;
  hooks = h || {};
  if (refs.tabs) refs.tabs.addEventListener('click', onClick);
}

function sync(nodeTotal, attTotal, attSupported, activeView) {
  refs.tabNodes.textContent = nodeTotal;
  // 附件还在扫描时给「…」：不要用 0 冒充「附件回收站是空的」
  refs.tabAtts.textContent = attTotal === null || attTotal === undefined ? '…' : attTotal;
  const nodeTab = refs.tabNodes && refs.tabNodes.closest('.trash-tab');
  const attTab = refs.tabAtts && refs.tabAtts.closest('.trash-tab');
  if (attTab) attTab.hidden = !attSupported;   // 非 Windows 没有附件回收站，整块隐藏
  setTab(nodeTab, activeView === 'nodes');
  setTab(attTab, activeView === 'attachments');
}

function setTab(tab, active) {
  if (!tab) return;
  tab.classList.toggle('active', active);
  tab.disabled = false;   // 空的一侧也能点：用户明确要能切过去看空态
}

function onClick(event) {
  const btn = event.target.closest('.trash-tab');
  if (!btn || btn.disabled) return;
  if (btn.dataset.view === hooks.getView()) return;
  hooks.onSwitch(btn.dataset.view);
}

G.trashtabs = { init, sync };
})(window.Garden);
