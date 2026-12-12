window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 树空白区右键菜单：建在「当前所在层」，外加展开/收起与刷新。

const SEP = { sep: true };

function items() {
  const act = G.ctxActions;
  // 不分类型（2026-10-28 拍板）：只剩一种节点，所以只有「新建列表」一个入口
  return [
    { id: 'newBoard', icon: '▦', label: '新建白板', run: () => G.whiteboard && G.whiteboard.createIn(act.currentFolder()) },
    { id: 'newFolder', icon: '📁', label: '新建列表', run: () => act.createIn(act.currentFolder()) },
    SEP,
    { id: 'expandAll', icon: '⊞', label: '展开全部', run: () => act.expandAll() },
    { id: 'collapseAll', icon: '⊟', label: '收起全部', run: () => act.collapseAll() },
    SEP,
    { id: 'refresh', icon: '↻', label: '刷新', run: () => act.refreshTree() },
  ];
}

G.ctxmenuBlank = { items };
})(window.Garden);
