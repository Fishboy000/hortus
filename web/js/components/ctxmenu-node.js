window.Garden = window.Garden || {};
(function (G) {
'use strict';
// 节点右键菜单的内容。只描述「有什么项」，真正干活在 ctxmenu-actions.js。
// 2026-12-09 起移除「打开」「新建子项」：打开走单击 / 双击，新建走左树空白区菜单。

const SEP = { sep: true };

function items(node) {
  const act = G.ctxActions;
  const starred = !!node.is_starred;
  const kids = (node.children || []).length;
  const enc = G.encryption ? G.encryption.state() : null;
  const nodeEnc = [
    { id: 'encrypt', icon: node.is_encrypted ? '🔓' : '🔒',
      label: node.is_encrypted ? '解密这个节点…' : '加密这个节点…',
      run: () => act.toggleEncryption(node) },
  ];
  const encItems = G.encryption ? [
    ...nodeEnc,
    ...(enc && enc.configured
      ? [{ id: 'encPass', icon: '🔑', label: '修改主密码…', run: () => act.changeEncryptionPassword() }]
      : []),
    ...(enc && enc.unlocked
      ? [{ id: 'encLock', icon: '🔐', label: '锁定已加密内容', run: () => act.lockEncryption() }]
      : []),
  ] : [];
  return [
    { id: 'rename', icon: '✏️', label: '重命名', run: () => act.renameNode(node) },
    { id: 'star', icon: starred ? '★' : '☆', label: starred ? '取消收藏' : '收藏', run: () => act.toggleStar(node) },
    { id: 'tags', icon: '▤', label: '编辑标签…', run: () => act.editTags(node) },
    { id: 'move', icon: '➜', label: '移动到…', run: () => act.moveNode(node) },
    { id: 'export', icon: '⇩', label: '导出…', run: () => act.exportNode(node) },
    ...(encItems.length ? [SEP, ...encItems] : []),
    SEP,
    { id: 'copyRef', icon: '🔗', label: '复制引用名', run: () => act.copyRef(node) },
    { id: 'addRef', icon: '⛓', label: '添加到其他列表（引用）…', run: () => act.addNodeRef(node) },
    { id: 'copyPath', icon: '⌘', label: '复制路径', run: () => act.copyPath(node) },
    { id: 'backlinks', icon: '⇄', label: '查看反链', run: () => act.showBacklinks(node) },
    { id: 'history', icon: '📜', label: '查看历史版本…', run: () => act.showHistory(node) },
    SEP,
    { id: 'trash', icon: '🗑', label: '放入回收站', danger: true, run: () => act.trashNode(node) },
  ];
}

G.ctxmenuNode = { items };
})(window.Garden);
