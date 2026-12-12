window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 多选态的右键菜单。只在「右键落在选中集里、且选了 2 项以上」时出现
//（点在选区外由 app-wire.js 先收窄成单选，走 ctxmenu-node.js 那一份）。
//
// 只给真批量做的事开口子；其余一律置灰并写明理由——菜单一半能点、一半点了报错，
// 比整排灰更难用。批量标签不是「少一个入口」，而是另一套语义（给 N 个加/减标签），
// 所以这里也置灰，等它单独一期。

const SEP = { sep: true };

function items(nodes) {
  const list = nodes || [];
  const n = list.length;
  const act = G.ctxActions;
  const allStarred = list.every((node) => node.is_starred);
  const off = (label, why) => ({ label, icon: '', disabled: true, why });
  return [
    { id: 'move', icon: '➜', label: `移动到…（${n} 项）`, run: () => act.moveNodes(list) },
    { id: 'export', icon: '⇩', label: `导出（${n} 项）`, run: () => act.exportNodes(list) },
    {
      id: 'star',
      icon: allStarred ? '★' : '☆',
      label: allStarred ? `取消收藏（${n} 项）` : `收藏（${n} 项）`,
      run: () => act.starNodes(list, !allStarred),
    },
    SEP,
    { id: 'copyPath', icon: '⌘', label: `复制路径（${n} 条）`, run: () => act.copyPaths(list) },
    { id: 'copyRef', icon: '🔗', label: `复制引用名（${n} 条）`, run: () => act.copyNodeRefs(list) },
    SEP,
    off('重命名', '多选时只能改一个名字'),
    off('编辑标签…', '批量加减标签还没做（不是「少个入口」，是另一套语义）'),
    off('加密 / 解密', '加密一次只针对一个节点'),
    off('查看反链', '反链属于「当前打开的那一个」'),
    SEP,
    {
      id: 'trash',
      icon: '🗑',
      label: `放入回收站（${n} 项）`,
      danger: true,
      run: () => act.trashNodes(list),
    },
  ];
}

G.ctxmenuNodes = { items };
})(window.Garden);
