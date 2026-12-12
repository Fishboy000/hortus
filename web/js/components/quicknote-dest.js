window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 快捷记录的目标位置：解析与显示。
// 目标是文件夹 id；失效时统一回落到默认收件箱（草稿箱）。
// 「更换」直接复用右键菜单「移动到…」的节点选择器（G.ctxmenuMove.openTarget）。

function inboxId(data) {
  const inbox = data && data.inbox;
  return inbox && inbox.id !== undefined ? inbox.id : null;
}

function destOf(data, id) {
  const list = (data && data.destinations) || [];
  const found = id === null || id === undefined ? null : list.find((item) => item.id === id);
  if (found) return found;
  const inbox = (data && data.inbox) || {};
  return {
    id: inbox.id === undefined ? null : inbox.id,
    name: inbox.name || '根目录',
    path: inbox.name || '根目录',
  };
}

function normalize(state) {
  const list = (state.data && state.data.destinations) || [];
  const inbox = inboxId(state.data);
  if (state.destId === undefined) state.destId = inbox;
  if (state.destId === null) return;
  if (state.destId !== inbox && !list.some((item) => item.id === state.destId)) {
    state.destId = inbox;
  }
}

function render(state, refs) {
  const dest = destOf(state.data, state.destId);
  refs.destName.textContent = dest.name;
  refs.destPath.textContent = dest.path || dest.name;
  refs.destPath.title = dest.path || dest.name;
}

/* 沿用「移动到…」的节点选择器：只显示文件夹，当前目标置灰；选完回调交给主控存草稿 */
function pick(state, refs, after) {
  const move = G.ctxmenuMove;
  if (!move || !move.openTarget) return;
  move.openTarget({
    title: '存入哪个文件夹',
    hint: '',
    okText: '存到这里',
    banned: new Set(),
    current: state.destId,
    currentText: '当前目标',
    allowRoot: state.destId === null,
    foldersOnly: true,
    onPick: (id, close) => {
      close();
      state.destId = id;
      render(state, refs);
      if (after) after();
    },
  });
}

G.qnDest = { inboxId, destOf, normalize, render, pick };
})(window.Garden);
