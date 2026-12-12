window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 快捷记录面板的键盘：Esc 返回选择页/关闭、Ctrl+Enter 提交、Tab 在面板内循环。
// 主控只传回调进来，本模块不碰状态。

function bind(ctx) {
  document.addEventListener('keydown', (event) => onKey(event, ctx), true);
}

function onKey(event, ctx) {
  if (!ctx.isOpen()) return;
  // 「更换目标文件夹」复用的右键菜单弹层叠在面板上，Esc / Tab 归它自己处理
  if (G.ctxmenuDialog && G.ctxmenuDialog.isOpen()) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    ctx.close();
    return;
  }
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault();
    if (ctx.canSubmit()) ctx.submit();
    return;
  }
  if (event.key === 'Tab') trapTab(event);
}

function trapTab(event) {
  const nodes = Array.from(document.querySelectorAll(
    '.qn-dlg button:not([disabled]), .qn-dlg input, .qn-dlg textarea'))
    .filter((node) => node.offsetParent !== null);
  if (!nodes.length) return;
  const first = nodes[0];
  const last = nodes[nodes.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

G.qnKeys = { bind };
})(window.Garden);
