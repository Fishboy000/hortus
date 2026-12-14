window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 移动类撤销 / 重做：会话级短栈，只管节点换父级、附件换归属、附件引用改挂。
// 正文编辑器自己的 Ctrl+Z 不经过这里；键盘分派在 app-keys.js 做焦点隔离。

const { api } = G.api;
const { actionToast } = G.ui;

let state = {
  can_undo: false, can_redo: false,
  undo_label: null, redo_label: null,
  undo_count: 0, redo_count: 0,
};

function apply(next) {
  if (next && typeof next === 'object') state = Object.assign({}, state, next);
  return state;
}

async function refresh() {
  const res = await api.moveUndoState().catch(() => null);
  return apply(res);
}

function canUndo() { return !!state.can_undo; }
function canRedo() { return !!state.can_redo; }

async function undo() {
  if (!state.can_undo) return false;
  const res = await api.moveUndo().catch(() => null);
  if (!res) return false;
  apply(res);
  await after(res, 'undo');
  return true;
}

async function redo() {
  if (!state.can_redo) return false;
  const res = await api.moveRedo().catch(() => null);
  if (!res) return false;
  apply(res);
  await after(res, 'redo');
  return true;
}

/* 移动成功后的提示：只保留一个「撤销」按钮。撤销 / 重做成功后不再弹出带按钮的
   往返气泡，避免连点按钮形成“撤销 → 重做 → 撤销”的循环；快捷键仍可继续操作。 */
function notify(message) {
  refresh().then((next) => {
    if (!next.can_undo) {
      G.ui.toast(message);
      return;
    }
    actionToast({
      message,
      label: '撤销',
      duration: 3000,
      onAction: () => undo(),
    });
  });
}

async function after(res, direction) {
  await reloadViews();
  const label = res.done || (direction === 'undo' ? '上一步移动' : '刚才的移动');
  G.ui.toast(`${direction === 'undo' ? '已撤销' : '已重做'}：${label}`);
}

async function reloadViews() {
  if (G.appdata && G.appdata.reloadTree) {
    await G.appdata.reloadTree();
    if (G.appside && G.appside.renderTree) G.appside.renderTree();
  }
  if (G.attachview && G.attachview.reload) G.attachview.reload();
  if (G.attachinline && G.attachinline.refresh) G.attachinline.refresh();
  if (G.attachpanel && G.attachpanel.refreshAll) G.attachpanel.refreshAll();
  if (G.attachpanel && !G.attachpanel.refreshAll && G.attachpanel.refresh) G.attachpanel.refresh();
}

function init() {
  refresh().catch(() => {});
}

G.moveundo = { init, refresh, notify, undo, redo, canUndo, canRedo, state: () => state };
})(window.Garden);
