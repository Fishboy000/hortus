/* 起始页收藏条目的右键菜单项：纯数据 + 注册工厂。

   从 bookmarks.js 拆出来的直接原因是那边贴着 400 行红线；更深一层的原因
   是两件事的口径不同：这里只管「有哪些项、点了调什么」，树 / 视图 / 写接口
   全由 ctx 注入——本文件不持有状态，也不该自己发请求，否则又多一份真相。

   菜单项自带 run 闭包，menu.js 只负责弹出与键盘，不必知道树的形状。
   删除放最后并标红；移动只留一项「移动…」，点开 bmmove 的选择卡片再挑落点
   （旧的逐目标列表会随文件夹增长撑爆菜单，2026-11-16 用户明确改口径）。

   纯函数挂 module.exports，Node 里可直接 require 做单测。 */
(function (G, isNode) {
  'use strict';

  /* 从 bookmarks.js 搬来：按地址找条目，顺带告诉回调它挂在哪个文件夹下。 */
  function walkFind(tree, url, visit) {
    function walk(nodes, parentId) {
      (nodes || []).forEach(function (node) {
        /* 不依赖全局 bmfolder：Node 单测里没有那个模块，而且 folder 一定带
           children 数组（空文件夹也有）、网址条目一定带 url，形状本身就够判。 */
        if (node.type === 'folder' || Array.isArray(node.children)) {
          walk(node.children || [], node.id);
        } else if (node.url === url) {
          visit(node, parentId);
        }
      });
    }
    walk(tree, '');
  }

  /* 移动只有一项：点开选择器再挑落点。act.moveFolder / act.move 不接目标 id，
     由 bookmarks.js 打开 bmmove 并把选中的落点交给写请求。 */
  function folderItems(name, act) {
    return [
      { label: name || '未命名文件夹', head: true },
      { sep: true },
      { label: '重命名…', act: 'bm-rename', run: act.rename },
      { label: '移动…', act: 'bm-folder-move', run: act.moveFolder },
      { sep: true },
      { label: '删除文件夹', act: 'bm-remove', danger: true, run: act.remove }
    ];
  }

  function itemItems(name, act) {
    return [
      { label: name, head: true },
      { sep: true },
      { label: '编辑 / 命名…', act: 'bm-edit', run: act.edit },
      { label: '移动…', act: 'bm-move', run: act.move },
      { sep: true },
      { label: '删除收藏', act: 'bm-remove', danger: true, run: act.remove }
    ];
  }

  /* ctx: { tree(), folder(id), renameFolder(node), moveFolder(node),
            removeFolder(node), editItem(item), moveItem(item, parentId),
            removeItem(item) }
     moveFolder / moveItem 接节点本身（不是落点 id）：由注入方打开选择器，
     选中后再发写请求。moveItem 的第二参是树里真实的父文件夹 id——搜索态的
     view 未必等于它所在文件夹，禁用「已在此处」要用真值。
     folder 只接 id：注入方必须自己把 tree 闭包包住。裸传两参的 folderOf 会变成
     folderOf('f1', undefined) → null → 菜单空数组，表现是一条 12px 白条
     （2026-11-16 真浏览器取证；测试 test_bookmark_menu_ui.py 钉着）。 */
  function factory(ctx) {
    return function (id, kind) {
      if (!ctx || !ctx.tree) return [];
      if (kind === 'folder') {
        var node = ctx.folder ? ctx.folder(id) : null;
        if (!node) return [];
        return folderItems(node.name, {
          rename: function () { ctx.renameFolder(node); },
          moveFolder: function () { ctx.moveFolder(node); },
          remove: function () { ctx.removeFolder(node); }
        });
      }
      var item = null;
      var parent = '';
      walkFind(ctx.tree(), id, function (hit, at) { item = hit; parent = at || ''; });
      if (!item) return [];
      return itemItems(item.name || item.url, {
        edit: function () { ctx.editItem(item); },
        move: function () { ctx.moveItem(item, parent); },
        remove: function () { ctx.removeItem(item); }
      });
    };
  }

  var pure = {
    walkFind: walkFind, folderItems: folderItems,
    itemItems: itemItems, factory: factory
  };
  if (isNode) { module.exports = pure; }
  if (G) { G.DGStart = G.DGStart || {}; G.DGStart.bmmenu = pure; }
})(typeof window !== 'undefined' ? window : null,
   typeof module !== 'undefined' && !!module.exports);
